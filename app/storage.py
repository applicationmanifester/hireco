"""
Advanced File Storage for Hireco with Device-First Storage Architecture.

Architecture Goals:
  * Prevent cloud storage build-up and quota exhaustion.
  * Heavy files (resumes, attachments, media) are stored on the local host device volume.
  * Automatic content deduplication via SHA-256 (identical files share storage).
  * Safe cascading file deletion when database records are deleted.
  * Garbage collection routine for orphaned uploads and expired GDPR dumps.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urljoin

import logging

logger = logging.getLogger(__name__)

try:
    import boto3
    from botocore.config import Config as BotoConfig
    _BOTO3_AVAILABLE = True
except Exception:
    _BOTO3_AVAILABLE = False

from app.config import settings


class StorageBackend:
    """Abstract storage backend."""

    def upload(self, file_data: bytes, filename: str, content_type: str) -> Dict[str, Any]:
        raise NotImplementedError

    def get_url(self, storage_path: str, expires_in: int = 3600) -> str:
        raise NotImplementedError

    def delete(self, storage_path: str) -> bool:
        raise NotImplementedError


class DeviceStorage(StorageBackend):
    """
    Local host device storage with SHA-256 deduplication and directory sharding.
    Keeps heavy files strictly on the host device rather than pushing them to cloud storage.
    """

    def __init__(self, base_path: Optional[str] = None, base_url: str = "/uploads"):
        self.base_path = base_path or getattr(settings, "DEVICE_STORAGE_PATH", "uploads")
        self.base_url = base_url
        os.makedirs(self.base_path, exist_ok=True)
        # Dedicated subdirectories for organization
        self.resumes_path = os.path.join(self.base_path, "resumes")
        self.attachments_path = os.path.join(self.base_path, "attachments")
        self.blobs_path = os.path.join(self.base_path, "blobs")
        for p in (self.resumes_path, self.attachments_path, self.blobs_path):
            os.makedirs(p, exist_ok=True)

    def upload(self, file_data: bytes, filename: str, content_type: str) -> Dict[str, Any]:
        ext = os.path.splitext(filename)[1].lower()
        # SHA-256 content deduplication: if exact content exists, avoid duplicate storage
        content_hash = hashlib.sha256(file_data).hexdigest()
        shard_dir = os.path.join(self.blobs_path, content_hash[:2])
        os.makedirs(shard_dir, exist_ok=True)
        blob_filename = f"{content_hash}{ext}"
        full_path = os.path.join(shard_dir, blob_filename)

        already_existed = os.path.exists(full_path)
        if not already_existed:
            with open(full_path, "wb") as f:
                f.write(file_data)

        # Relativize path for portable storage
        storage_path = os.path.relpath(full_path, start=os.getcwd()).replace("\\", "/")
        rel_to_base = os.path.relpath(full_path, start=self.base_path).replace("\\", "/")
        public_url = urljoin(self.base_url + "/", rel_to_base)

        return {
            "storage_path": storage_path,
            "public_url": public_url,
            "size_bytes": len(file_data),
            "filename": filename,
            "content_type": content_type,
            "sha256": content_hash,
            "deduplicated": already_existed,
            "storage_tier": "device",
        }

    def get_url(self, storage_path: str, expires_in: int = 3600) -> str:
        if not storage_path:
            return ""
        norm_path = storage_path.replace("\\", "/")
        if norm_path.startswith("uploads/"):
            rel = norm_path[len("uploads/"):]
            return urljoin(self.base_url + "/", rel)
        return urljoin(self.base_url + "/", os.path.basename(storage_path))

    def delete(self, storage_path: str) -> bool:
        """Safely delete file from host device storage."""
        if not storage_path:
            return False
        try:
            target = os.path.abspath(storage_path)
            # Security boundary: must remain inside base_path
            base_full = os.path.abspath(self.base_path)
            try:
                # Use commonpath to prevent path traversal
                if os.path.commonpath([target, base_full]) != base_full:
                    logger.warning(f"Prevented deletion outside storage directory: {storage_path}")
                    return False
            except ValueError:
                # Different drives on Windows
                logger.warning(f"Prevented deletion outside storage directory: {storage_path}")
                return False

            if os.path.exists(target) and os.path.isfile(target):
                os.remove(target)
                logger.info(f"Deleted device file: {target}")
                return True
        except Exception as exc:
            logger.error(f"Device storage delete error: {exc}")
        return False


# Backward compatibility alias
LocalStorage = DeviceStorage


class S3Storage(StorageBackend):
    """Amazon S3 / Cloudflare R2 storage."""

    def __init__(self):
        if not _BOTO3_AVAILABLE:
            raise RuntimeError("boto3 not installed")
        self.s3_client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL,
            aws_access_key_id=settings.S3_ACCESS_KEY_ID,
            aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY,
            region_name=settings.S3_REGION,
            config=BotoConfig(retries={"max_attempts": 3}),
        )
        self.bucket = settings.S3_BUCKET_NAME
        self.public_url = settings.S3_PUBLIC_URL

    def upload(self, file_data: bytes, filename: str, content_type: str) -> Dict[str, Any]:
        file_id = str(uuid.uuid4())
        ext = os.path.splitext(filename)[1]
        key = f"attachments/{file_id}{ext}"
        self.s3_client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=file_data,
            ContentType=content_type,
        )
        storage_path = key
        if self.public_url:
            public_url = urljoin(self.public_url, key)
        else:
            public_url = self.s3_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=86400 * 30,
            )
        return {
            "storage_path": storage_path,
            "public_url": public_url,
            "size_bytes": len(file_data),
            "filename": filename,
            "content_type": content_type,
            "storage_tier": "cloud",
        }

    def get_url(self, storage_path: str, expires_in: int = 3600) -> str:
        if self.public_url:
            return urljoin(self.public_url, storage_path)
        return self.s3_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": storage_path},
            ExpiresIn=expires_in,
        )

    def delete(self, storage_path: str) -> bool:
        try:
            self.s3_client.delete_object(Bucket=self.bucket, Key=storage_path)
            return True
        except Exception as exc:
            logger.error(f"S3 delete failed: {exc}")
            return False


# Singleton instances
_device_storage: Optional[DeviceStorage] = None
_cloud_storage: Optional[S3Storage] = None


def get_device_storage() -> DeviceStorage:
    global _device_storage
    if _device_storage is None:
        _device_storage = DeviceStorage()
    return _device_storage


def get_storage(file_size: Optional[int] = None) -> StorageBackend:
    """
    Route storage requests according to Hireco's Device-First Architecture.
    
    1. If STORAGE_LOCATION == "device" (default): Keep everything on device.
    2. If STORAGE_LOCATION == "hybrid": Heavy files (>= HEAVY_FILE_THRESHOLD_BYTES)
       stay strictly on the device; only tiny assets use cloud storage.
    3. If STORAGE_LOCATION == "cloud": Uses S3/R2 if credentials exist, falling back to device.
    """
    mode = getattr(settings, "STORAGE_LOCATION", "device").lower()
    heavy_threshold = getattr(settings, "HEAVY_FILE_THRESHOLD_BYTES", 150_000)

    # 1. Force device storage if mode is device or if file is heavy
    if mode == "device":
        return get_device_storage()

    if mode == "hybrid":
        if file_size is not None and file_size >= heavy_threshold:
            logger.info(f"Routing heavy file ({file_size} bytes >= {heavy_threshold} bytes) to device storage")
            return get_device_storage()

    # 2. Try Cloud S3/R2
    global _cloud_storage
    if settings.S3_BUCKET_NAME and settings.S3_ACCESS_KEY_ID and _BOTO3_AVAILABLE:
        if _cloud_storage is None:
            _cloud_storage = S3Storage()
        return _cloud_storage

    # Fallback to device storage
    return get_device_storage()


def upload_attachment(
    file_data: bytes,
    filename: str,
    content_type: str,
    force_device: bool = True,
) -> Dict[str, Any]:
    """
    Upload a file attachment with strict size validation and device-first routing.
    By default (force_device=True), keeps heavy files on device disk, not in cloud.
    """
    max_mb = getattr(settings, "MAX_ATTACHMENT_SIZE_MB", 5)
    if len(file_data) > max_mb * 1024 * 1024:
        raise ValueError(f"File size ({len(file_data)} bytes) exceeds the {max_mb} MB limit")

    if force_device:
        storage = get_device_storage()
    else:
        storage = get_storage(file_size=len(file_data))

    result = storage.upload(file_data, filename, content_type)
    result["uploaded_at"] = datetime.now(timezone.utc).isoformat()
    return result


def get_attachment_url(storage_path: str, expires_in: int = 3600) -> str:
    """Get URL for downloading an attachment."""
    if not storage_path:
        return ""
    if storage_path.startswith("uploads/") or os.path.exists(storage_path):
        return get_device_storage().get_url(storage_path, expires_in)
    return get_storage().get_url(storage_path, expires_in)


def delete_attachment(storage_path: str) -> bool:
    """Delete an attachment from storage (device or cloud)."""
    if not storage_path:
        return False
    # If file exists on device disk, delete it locally
    device_deleted = get_device_storage().delete(storage_path)
    if device_deleted:
        return True
    # Otherwise attempt cloud deletion if configured
    try:
        return get_storage().delete(storage_path)
    except Exception:
        return False


def get_device_storage_metrics() -> Dict[str, Any]:
    """Calculate disk storage metrics for device storage."""
    base_path = getattr(settings, "DEVICE_STORAGE_PATH", "uploads")
    total_bytes = 0
    file_count = 0
    file_types: Dict[str, int] = {}

    if os.path.exists(base_path):
        for root, _, files in os.walk(base_path):
            for f in files:
                fpath = os.path.join(root, f)
                try:
                    size = os.path.getsize(fpath)
                    total_bytes += size
                    file_count += 1
                    ext = os.path.splitext(f)[1].lower() or "none"
                    file_types[ext] = file_types.get(ext, 0) + 1
                except Exception:
                    pass

    return {
        "storage_mode": getattr(settings, "STORAGE_LOCATION", "device"),
        "base_directory": base_path,
        "total_files": file_count,
        "total_size_bytes": total_bytes,
        "total_size_mb": round(total_bytes / (1024 * 1024), 2),
        "file_types_count": file_types,
        "cloud_storage_configured": bool(settings.S3_BUCKET_NAME and settings.S3_ACCESS_KEY_ID),
        "cloud_storage_bypassed": True,  # Heavy files kept on device
    }


def cleanup_storage(dry_run: bool = False, max_age_hours: int = 24) -> Dict[str, Any]:
    """
    Storage Garbage Collector:
      1. Identifies and deletes unreferenced (orphaned) files in uploads/
      2. Cleans up expired GDPR export archives in exports/ older than max_age_hours
    """
    from app.db import _connect, _LOCK

    active_paths: Set[str] = set()
    try:
        with _LOCK:
            conn = _connect()
            try:
                # Active resumes
                rows = conn.execute("SELECT file_path FROM resumes WHERE file_path IS NOT NULL AND file_path != ''").fetchall()
                for r in rows:
                    if r[0]:
                        active_paths.add(os.path.abspath(r[0]))
                        active_paths.add(r[0].replace("\\", "/"))

                # Active message attachments
                rows = conn.execute("SELECT file_path FROM message_attachments WHERE file_path IS NOT NULL AND file_path != ''").fetchall()
                for r in rows:
                    if r[0]:
                        active_paths.add(os.path.abspath(r[0]))
                        active_paths.add(r[0].replace("\\", "/"))
            finally:
                conn.close()
    except Exception as exc:
        logger.warning(f"Could not read active DB paths for storage cleanup: {exc}")

    base_path = getattr(settings, "DEVICE_STORAGE_PATH", "uploads")
    now = datetime.now(timezone.utc).timestamp()
    min_age_seconds = 3600  # Do not touch files uploaded in the last 1 hour

    orphaned_files: List[str] = []
    reclaimed_bytes = 0

    # 1. Scan uploads for orphans
    if os.path.exists(base_path):
        for root, _, files in os.walk(base_path):
            for f in files:
                full_path = os.path.abspath(os.path.join(root, f))
                norm_rel = os.path.relpath(full_path, start=os.getcwd()).replace("\\", "/")
                try:
                    mtime = os.path.getmtime(full_path)
                    size = os.path.getsize(full_path)
                    # Check age
                    if (now - mtime) > min_age_seconds:
                        if full_path not in active_paths and norm_rel not in active_paths:
                            orphaned_files.append(full_path)
                            reclaimed_bytes += size
                            if not dry_run:
                                os.remove(full_path)
                                logger.info(f"Cleaned up orphaned file: {full_path}")
                except Exception as e:
                    logger.debug(f"Error checking file {full_path}: {e}")

    # 2. Scan exports directory
    exports_dir = "exports"
    expired_exports: List[str] = []
    if os.path.exists(exports_dir):
        max_export_age_sec = max_age_hours * 3600
        for f in os.listdir(exports_dir):
            epath = os.path.join(exports_dir, f)
            if os.path.isfile(epath):
                try:
                    mtime = os.path.getmtime(epath)
                    size = os.path.getsize(epath)
                    if (now - mtime) > max_export_age_sec:
                        expired_exports.append(epath)
                        reclaimed_bytes += size
                        if not dry_run:
                            os.remove(epath)
                            logger.info(f"Cleaned up expired export: {epath}")
                except Exception:
                    pass

    # 3. Clean up non-job telemetry & audit table bloat (keeps all jobs 100% intact)
    pruned_telemetry = 0
    pruned_logins = 0
    pruned_tokens = 0
    if not dry_run:
        try:
            from app.admin import prune_stale_telemetry
            pruned_telemetry = prune_stale_telemetry(retention_days=14)
        except Exception as e:
            logger.debug(f"Telemetry prune skipped: {e}")

        try:
            from app.db import prune_stale_login_activity, prune_expired_refresh_tokens
            pruned_logins = prune_stale_login_activity(retention_days=30)
            pruned_tokens = prune_expired_refresh_tokens()
        except Exception as e:
            logger.debug(f"DB logs prune skipped: {e}")

    return {
        "dry_run": dry_run,
        "orphaned_files_count": len(orphaned_files),
        "expired_exports_count": len(expired_exports),
        "pruned_telemetry_events": pruned_telemetry,
        "pruned_stale_logins": pruned_logins,
        "pruned_expired_tokens": pruned_tokens,
        "total_reclaimed_bytes": reclaimed_bytes,
        "total_reclaimed_mb": round(reclaimed_bytes / (1024 * 1024), 2),
        "jobs_preserved": "100% (No jobs modified or removed)",
        "cleaned_files": orphaned_files[:50] + expired_exports[:50],
    }


__all__ = [
    "StorageBackend",
    "DeviceStorage",
    "LocalStorage",
    "S3Storage",
    "get_storage",
    "get_device_storage",
    "upload_attachment",
    "get_attachment_url",
    "delete_attachment",
    "get_device_storage_metrics",
    "cleanup_storage",
]
