"""
Message queue infrastructure with Kafka, Redis Streams, and RabbitMQ support.
"""
import asyncio
import json
import logging
import uuid
from abc import ABC, abstractmethod
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Callable, AsyncGenerator, TypeVar, Generic
from enum import Enum
import pickle

from aiokafka import AIOKafkaProducer, AIOKafkaConsumer
from aiokafka.structs import TopicPartition
import redis.asyncio as redis

from ..config import get_settings, KafkaConfig, RedisConfig
from ..models import JobEvent, CompanyEvent, MetricEvent, Job, Company, ProcessingStatus

logger = logging.getLogger(__name__)

T = TypeVar("T")


class MessageQueue(ABC, Generic[T]):
    """Abstract message queue interface."""
    
    @abstractmethod
    async def connect(self):
        pass
    
    @abstractmethod
    async def disconnect(self):
        pass
    
    @abstractmethod
    async def publish(self, topic: str, message: T, key: str = None) -> bool:
        pass
    
    @abstractmethod
    async def subscribe(self, topics: List[str], handler: Callable[[T], Any], group_id: str = None):
        pass
    
    @abstractmethod
    async def health_check(self) -> Dict[str, Any]:
        pass


@dataclass
class KafkaMessage:
    """Kafka message wrapper."""
    topic: str
    partition: int
    offset: int
    key: Optional[bytes]
    value: bytes
    timestamp: datetime
    headers: List[tuple]


class KafkaQueue(MessageQueue[Dict[str, Any]]):
    """Kafka message queue implementation."""
    
    def __init__(self, config: KafkaConfig):
        self.config = config
        self.producer: Optional[AIOKafkaProducer] = None
        self.consumers: Dict[str, AIOKafkaConsumer] = {}
        self._running = False
    
    async def connect(self):
        """Initialize Kafka producer."""
        self.producer = AIOKafkaProducer(
            bootstrap_servers=self.config.bootstrap_servers,
            client_id=self.config.client_id,
            **self.config.producer_config,
            value_serializer=lambda v: json.dumps(v, default=str).encode(),
            key_serializer=lambda k: k.encode() if k else None,
        )
        await self.producer.start()
        logger.info(f"Kafka producer connected: {self.config.bootstrap_servers}")
    
    async def disconnect(self):
        """Close Kafka connections."""
        if self.producer:
            await self.producer.stop()
        for consumer in self.consumers.values():
            await consumer.stop()
        self.consumers.clear()
        logger.info("Kafka disconnected")
    
    async def publish(self, topic: str, message: Dict[str, Any], key: str = None) -> bool:
        """Publish message to Kafka topic."""
        if not self.producer:
            raise RuntimeError("Producer not connected")
        
        try:
            # Add metadata
            enriched_message = {
                **message,
                "_meta": {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "message_id": str(uuid.uuid4()),
                    "source": "job-intelligence",
                }
            }
            
            await self.producer.send_and_wait(
                topic,
                value=enriched_message,
                key=key,
            )
            return True
        except Exception as e:
            logger.error(f"Kafka publish error: {e}")
            return False
    
    async def publish_batch(self, topic: str, messages: List[Dict[str, Any]], keys: List[str] = None) -> bool:
        """Publish multiple messages in batch."""
        if not self.producer:
            raise RuntimeError("Producer not connected")
        
        try:
            batch = self.producer.create_batch()
            for i, msg in enumerate(messages):
                enriched = {
                    **msg,
                    "_meta": {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "message_id": str(uuid.uuid4()),
                        "source": "job-intelligence",
                    }
                }
                key = keys[i] if keys and i < len(keys) else None
                batch.append(
                    key=key.encode() if key else None,
                    value=json.dumps(enriched, default=str).encode(),
                    timestamp=int(datetime.now(timezone.utc).timestamp() * 1000),
                )
            
            partitions = await self.producer.partitions_for(topic)
            if partitions:
                tp = TopicPartition(topic, list(partitions)[0])
                await self.producer.send_batch(batch, tp)
            return True
        except Exception as e:
            logger.error(f"Kafka batch publish error: {e}")
            return False
    
    async def subscribe(
        self,
        topics: List[str],
        handler: Callable[[KafkaMessage], Any],
        group_id: str = None,
    ):
        """Subscribe to Kafka topics."""
        consumer = AIOKafkaConsumer(
            *topics,
            bootstrap_servers=self.config.bootstrap_servers,
            group_id=group_id or self.config.group_id,
            **self.config.consumer_config,
            value_deserializer=lambda v: json.loads(v.decode()),
            key_deserializer=lambda k: k.decode() if k else None,
        )
        
        await consumer.start()
        self.consumers[group_id or "default"] = consumer
        self._running = True
        
        logger.info(f"Kafka consumer started for topics: {topics}, group: {group_id}")
        
        try:
            async for msg in consumer:
                if not self._running:
                    break
                
                kafka_msg = KafkaMessage(
                    topic=msg.topic,
                    partition=msg.partition,
                    offset=msg.offset,
                    key=msg.key,
                    value=msg.value,
                    timestamp=datetime.fromtimestamp(msg.timestamp / 1000, tz=timezone.utc),
                    headers=msg.headers or [],
                )
                
                try:
                    await handler(kafka_msg)
                except Exception as e:
                    logger.error(f"Message handler error: {e}", exc_info=True)
        finally:
            await consumer.stop()
            self.consumers.pop(group_id or "default", None)
    
    async def stop_consumers(self):
        """Stop all consumers."""
        self._running = False
        for consumer in self.consumers.values():
            await consumer.stop()
        self.consumers.clear()
    
    async def health_check(self) -> Dict[str, Any]:
        try:
            # Check if producer can connect
            if self.producer:
                # Try to get metadata
                metadata = await self.producer._client.fetch_cluster_metadata()
                return {
                    "status": "healthy",
                    "brokers": len(metadata.brokers()),
                    "topics": len(metadata.topics()),
                }
            return {"status": "disconnected"}
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}


class RedisStreamQueue(MessageQueue[Dict[str, Any]]):
    """Redis Streams message queue implementation."""
    
    def __init__(self, config: RedisConfig, prefix: str = "stream:"):
        self.config = config
        self.prefix = prefix
        self.client: Optional[redis.Redis] = None
        self._running = False
    
    async def connect(self):
        """Initialize Redis connection."""
        self.client = redis.Redis.from_url(
            self.config.url,
            max_connections=self.config.max_connections,
            decode_responses=True,
        )
        logger.info(f"Redis Streams connected: {self.config.host}:{self.config.port}")
    
    async def disconnect(self):
        """Close Redis connection."""
        if self.client:
            await self.client.close()
        logger.info("Redis Streams disconnected")
    
    def _stream_key(self, topic: str) -> str:
        return f"{self.prefix}{topic}"
    
    async def publish(self, topic: str, message: Dict[str, Any], key: str = None) -> bool:
        """Publish message to Redis Stream."""
        if not self.client:
            raise RuntimeError("Redis not connected")
        
        try:
            enriched = {
                **message,
                "_meta": {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "message_id": str(uuid.uuid4()),
                    "source": "job-intelligence",
                }
            }
            
            # Use XADD with auto-generated ID
            stream_key = self._stream_key(topic)
            msg_id = await self.client.xadd(stream_key, enriched)
            
            # Trim stream to prevent unbounded growth (keep last 10000)
            await self.client.xtrim(stream_key, maxlen=10000, approximate=True)
            
            return True
        except Exception as e:
            logger.error(f"Redis Stream publish error: {e}")
            return False
    
    async def subscribe(
        self,
        topics: List[str],
        handler: Callable[[Dict[str, Any]], Any],
        group_id: str = None,
        consumer_id: str = None,
        block_ms: int = 5000,
    ):
        """Subscribe to Redis Streams using consumer groups."""
        if not self.client:
            raise RuntimeError("Redis not connected")
        
        group_id = group_id or "default"
        consumer_id = consumer_id or f"consumer-{uuid.uuid4().hex[:8]}"
        
        # Create consumer groups for each stream
        for topic in topics:
            stream_key = self._stream_key(topic)
            try:
                await self.client.xgroup_create(stream_key, group_id, id="0", mkstream=True)
            except redis.ResponseError as e:
                if "BUSYGROUP" not in str(e):
                    raise
        
        self._running = True
        logger.info(f"Redis Stream consumer started: {topics}, group: {group_id}")
        
        while self._running:
            try:
                # Read from all streams
                streams = {self._stream_key(t): ">" for t in topics}
                messages = await self.client.xreadgroup(
                    group_id,
                    consumer_id,
                    streams,
                    count=100,
                    block=block_ms,
                )
                
                if not messages:
                    continue
                
                for stream_key, stream_messages in messages:
                    topic = stream_key.replace(self.prefix, "")
                    for msg_id, msg_data in stream_messages:
                        try:
                            await handler({
                                "topic": topic,
                                "message_id": msg_id,
                                "data": msg_data,
                            })
                            # Acknowledge
                            await self.client.xack(stream_key, group_id, msg_id)
                        except Exception as e:
                            logger.error(f"Stream message handler error: {e}", exc_info=True)
                            # Don't ack - will be redelivered
                            
            except Exception as e:
                logger.error(f"Redis Stream consumer error: {e}", exc_info=True)
                await asyncio.sleep(5)
    
    async def stop_consumers(self):
        self._running = False
    
    async def health_check(self) -> Dict[str, Any]:
        try:
            await self.client.ping()
            return {"status": "healthy"}
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}


class RabbitMQQueue(MessageQueue[Dict[str, Any]]):
    """RabbitMQ message queue implementation."""
    
    def __init__(self, url: str = "amqp://guest:guest@localhost/"):
        self.url = url
        self.connection = None
        self.channel = None
        self._running = False
    
    async def connect(self):
        import aio_pika
        self.connection = await aio_pika.connect_robust(self.url)
        self.channel = await self.connection.channel()
        await self.channel.set_qos(prefetch_count=100)
        logger.info(f"RabbitMQ connected: {self.url}")
    
    async def disconnect(self):
        if self.connection:
            await self.connection.close()
        logger.info("RabbitMQ disconnected")
    
    async def publish(self, topic: str, message: Dict[str, Any], key: str = None) -> bool:
        import aio_pika
        if not self.channel:
            raise RuntimeError("Channel not connected")
        
        try:
            enriched = {
                **message,
                "_meta": {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "message_id": str(uuid.uuid4()),
                    "source": "job-intelligence",
                }
            }
            
            exchange = await self.channel.declare_exchange(
                "jobs", aio_pika.ExchangeType.TOPIC, durable=True
            )
            
            await exchange.publish(
                aio_pika.Message(
                    body=json.dumps(enriched, default=str).encode(),
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    headers={"key": key} if key else {},
                ),
                routing_key=topic,
            )
            return True
        except Exception as e:
            logger.error(f"RabbitMQ publish error: {e}")
            return False
    
    async def subscribe(
        self,
        topics: List[str],
        handler: Callable[[Dict[str, Any]], Any],
        group_id: str = None,
    ):
        import aio_pika
        if not self.channel:
            raise RuntimeError("Channel not connected")
        
        queue_name = f"jobs-{group_id or 'default'}"
        queue = await self.channel.declare_queue(queue_name, durable=True)
        
        exchange = await self.channel.declare_exchange(
            "jobs", aio_pika.ExchangeType.TOPIC, durable=True
        )
        
        for topic in topics:
            await queue.bind(exchange, routing_key=topic)
        
        self._running = True
        logger.info(f"RabbitMQ consumer started: {topics}, queue: {queue_name}")
        
        async with queue.iterator() as queue_iter:
            async for message in queue_iter:
                if not self._running:
                    break
                
                async with message.process():
                    try:
                        data = json.loads(message.body.decode())
                        await handler(data)
                    except Exception as e:
                        logger.error(f"RabbitMQ handler error: {e}", exc_info=True)
    
    async def stop_consumers(self):
        self._running = False
    
    async def health_check(self) -> Dict[str, Any]:
        try:
            if self.connection and not self.connection.is_closed:
                return {"status": "healthy"}
            return {"status": "disconnected"}
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}


# ============================================================================
# EVENT BUS
# ============================================================================

class EventBus:
    """High-level event bus for publishing/subscribing to domain events."""
    
    def __init__(self, queue: MessageQueue):
        self.queue = queue
        self._handlers: Dict[str, List[Callable]] = {}
        self._subscriptions: Dict[str, asyncio.Task] = {}
    
    async def publish_job_event(self, event: JobEvent) -> bool:
        """Publish job event."""
        return await self.queue.publish(
            "jobs.events",
            event.model_dump(),
            key=event.job_id
        )
    
    async def publish_company_event(self, event: CompanyEvent) -> bool:
        """Publish company event."""
        return await self.queue.publish(
            "companies.events",
            event.model_dump(),
            key=event.company_id
        )
    
    async def publish_metric(self, metric: MetricEvent) -> bool:
        """Publish metric event."""
        return await self.queue.publish(
            "metrics",
            metric.model_dump(),
            key=metric.metric_name
        )
    
    async def publish_job_created(self, job: Job) -> bool:
        event = JobEvent(
            event_type="created",
            job_id=job.id,
            job=job,
            source="scraper",
        )
        return await self.publish_job_event(event)
    
    async def publish_job_updated(self, job: Job, previous: Job, changed: List[str]) -> bool:
        event = JobEvent(
            event_type="updated",
            job_id=job.id,
            job=job,
            previous_job=previous,
            changed_fields=changed,
            source="processor",
        )
        return await self.publish_job_event(event)
    
    async def publish_job_deleted(self, job_id: str, job: Job) -> bool:
        event = JobEvent(
            event_type="deleted",
            job_id=job_id,
            job=job,
            source="cleanup",
        )
        return await self.publish_job_event(event)
    
    async def subscribe_job_events(
        self,
        handler: Callable[[JobEvent], Any],
        group_id: str = "job-processors",
    ):
        """Subscribe to job events."""
        async def wrapper(msg: Dict[str, Any]):
            data = msg.get("data", msg)
            event = JobEvent(**data)
            await handler(event)
        
        await self.queue.subscribe(["jobs.events"], wrapper, group_id)
    
    async def subscribe_company_events(
        self,
        handler: Callable[[CompanyEvent], Any],
        group_id: str = "company-processors",
    ):
        """Subscribe to company events."""
        async def wrapper(msg: Dict[str, Any]):
            data = msg.get("data", msg)
            event = CompanyEvent(**data)
            await handler(event)
        
        await self.queue.subscribe(["companies.events"], wrapper, group_id)
    
    async def start(self):
        """Start the event bus."""
        if hasattr(self.queue, 'connect'):
            await self.queue.connect()
    
    async def stop(self):
        """Stop the event bus."""
        await self.queue.stop_consumers()
        if hasattr(self.queue, 'disconnect'):
            await self.queue.disconnect()


# ============================================================================
# DEAD LETTER QUEUE
# ============================================================================

class DeadLetterQueue:
    """Dead letter queue for failed messages."""
    
    def __init__(self, redis_client: redis.Redis, prefix: str = "dlq:"):
        self.redis = redis_client
        self.prefix = prefix
    
    async def add(self, topic: str, message: Dict[str, Any], error: str, retry_count: int = 0):
        """Add failed message to DLQ."""
        dlq_entry = {
            "original_topic": topic,
            "message": message,
            "error": error,
            "retry_count": retry_count,
            "failed_at": datetime.now(timezone.utc).isoformat(),
            "id": str(uuid.uuid4()),
        }
        
        await self.redis.lpush(
            f"{self.prefix}{topic}",
            json.dumps(dlq_entry, default=str)
        )
        # Keep only last 10000 entries
        await self.redis.ltrim(f"{self.prefix}{topic}", 0, 9999)
    
    async def get(self, topic: str, count: int = 100) -> List[Dict[str, Any]]:
        """Get messages from DLQ."""
        entries = await self.redis.lrange(f"{self.prefix}{topic}", 0, count - 1)
        return [json.loads(e) for e in entries]
    
    async def retry(self, topic: str, queue: MessageQueue) -> int:
        """Retry messages from DLQ."""
        entries = await self.get(topic, 100)
        retried = 0
        
        for entry in entries:
            try:
                await queue.publish(entry["original_topic"], entry["message"])
                retried += 1
            except Exception as e:
                logger.error(f"DLQ retry failed: {e}")
        
        # Remove retried entries
        if retried > 0:
            await self.redis.ltrim(f"{self.prefix}{topic}", retried, -1)
        
        return retried
    
    async def clear(self, topic: str):
        """Clear DLQ for topic."""
        await self.redis.delete(f"{self.prefix}{topic}")


# ============================================================================
# PRIORITY QUEUE
# ============================================================================

class PriorityQueue:
    """Redis-based priority queue for scraping jobs."""
    
    def __init__(self, redis_client: redis.Redis, name: str = "scraping:priority"):
        self.redis = redis_client
        self.name = name
    
    async def push(self, job_id: str, priority: int, data: Dict[str, Any]):
        """Add job to priority queue (higher priority = higher score)."""
        entry = {
            "job_id": job_id,
            "data": data,
            "queued_at": datetime.now(timezone.utc).isoformat(),
        }
        # Use negative priority for max-heap behavior
        await self.redis.zadd(self.name, {json.dumps(entry, default=str): -priority})
    
    async def pop(self, count: int = 1) -> List[Dict[str, Any]]:
        """Pop highest priority jobs."""
        # Get top entries
        entries = await self.redis.zpopmin(self.name, count)
        results = []
        for entry_json, score in entries:
            entry = json.loads(entry_json)
            entry["priority"] = -score
            results.append(entry)
        return results
    
    async def peek(self, count: int = 10) -> List[Dict[str, Any]]:
        """Peek at highest priority jobs without removing."""
        entries = await self.redis.zrange(self.name, 0, count - 1, withscores=True)
        results = []
        for entry_json, score in entries:
            entry = json.loads(entry_json)
            entry["priority"] = -score
            results.append(entry)
        return results
    
    async def remove(self, job_id: str) -> bool:
        """Remove specific job from queue."""
        # Need to scan to find the entry
        entries = await self.redis.zrange(self.name, 0, -1, withscores=True)
        for entry_json, score in entries:
            entry = json.loads(entry_json)
            if entry.get("job_id") == job_id:
                await self.redis.zrem(self.name, entry_json)
                return True
        return False
    
    async def size(self) -> int:
        return await self.redis.zcard(self.name)
    
    async def update_priority(self, job_id: str, new_priority: int) -> bool:
        """Update job priority."""
        removed = await self.remove(job_id)
        if removed:
            # Re-add with new priority (need to get original data)
            entries = await self.redis.zrange(self.name, 0, -1, withscores=True)
            for entry_json, score in entries:
                entry = json.loads(entry_json)
                if entry.get("job_id") == job_id:
                    await self.push(job_id, new_priority, entry["data"])
                    return True
        return False


# ============================================================================
# GLOBAL INSTANCES
# ============================================================================

_kafka_queue: Optional[KafkaQueue] = None
_redis_stream_queue: Optional[RedisStreamQueue] = None
_event_bus: Optional[EventBus] = None
_dlq: Optional[DeadLetterQueue] = None
_priority_queue: Optional[PriorityQueue] = None


async def get_kafka_queue() -> KafkaQueue:
    global _kafka_queue
    if _kafka_queue is None:
        settings = get_settings()
        _kafka_queue = KafkaQueue(settings.kafka)
        await _kafka_queue.connect()
    return _kafka_queue


async def get_redis_stream_queue() -> RedisStreamQueue:
    global _redis_stream_queue
    if _redis_stream_queue is None:
        settings = get_settings()
        _redis_stream_queue = RedisStreamQueue(settings.storage.redis)
        await _redis_stream_queue.connect()
    return _redis_stream_queue


async def get_event_bus() -> EventBus:
    global _event_bus
    if _event_bus is None:
        # Prefer Kafka for production, Redis Streams for dev
        settings = get_settings()
        if settings.environment.value == "production":
            queue = await get_kafka_queue()
        else:
            queue = await get_redis_stream_queue()
        _event_bus = EventBus(queue)
        await _event_bus.start()
    return _event_bus


async def get_dlq() -> DeadLetterQueue:
    global _dlq
    if _dlq is None:
        settings = get_settings()
        redis_client = redis.Redis.from_url(settings.storage.redis.url)
        _dlq = DeadLetterQueue(redis_client)
    return _dlq


async def get_priority_queue() -> PriorityQueue:
    global _priority_queue
    if _priority_queue is None:
        settings = get_settings()
        redis_client = redis.Redis.from_url(settings.storage.redis.url)
        _priority_queue = PriorityQueue(redis_client)
    return _priority_queue


async def close_queues():
    global _kafka_queue, _redis_stream_queue, _event_bus, _dlq, _priority_queue
    if _kafka_queue:
        await _kafka_queue.disconnect()
    if _redis_stream_queue:
        await _redis_stream_queue.disconnect()
    if _event_bus:
        await _event_bus.stop()
    if _dlq and _dlq.redis:
        await _dlq.redis.close()
    if _priority_queue and _priority_queue.redis:
        await _priority_queue.redis.close()
    
    _kafka_queue = None
    _redis_stream_queue = None
    _event_bus = None
    _dlq = None
    _priority_queue = None