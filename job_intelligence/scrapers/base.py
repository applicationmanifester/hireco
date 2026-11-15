"""
Enterprise scraper base classes with anti-bot evasion, proxy rotation, and CAPTCHA solving.
"""
import asyncio
import random
import time
import logging
import uuid
from abc import ABC, abstractmethod
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, AsyncGenerator, Set, Tuple
from enum import Enum
from urllib.parse import urljoin, urlparse, parse_qs

import aiohttp
from aiohttp import ClientSession, ClientTimeout, TCPConnector
from playwright.async_api import async_playwright, Browser, BrowserContext, Page, Playwright
from curl_cffi import requests as curl_requests

from ...config import get_settings, BrowserConfig, ProxyConfig, CaptchaConfig, ScrapingConfig, RateLimitConfig
from ...models import Job, Company, JobSource, Location, Salary, ScrapingStatus, ScrapingJob
from ...infrastructure.cache import get_rate_limit_cache
from ...infrastructure.queue import get_priority_queue

logger = logging.getLogger(__name__)


class BrowserType(str, Enum):
    PLAYWRIGHT = "playwright"
    CURL_CFFI = "curl_cffi"
    AIOHTTP = "aiohttp"
    UNDETECTED = "undetected"


@dataclass
class ProxyInfo:
    """Proxy information with health tracking."""
    url: str
    username: str = ""
    password: str = ""
    country: str = ""
    is_residential: bool = False
    failures: int = 0
    last_used: float = 0
    last_success: float = 0
    avg_latency: float = 0
    banned_domains: Set[str] = field(default_factory=set)
    
    @property
    def is_healthy(self) -> bool:
        return self.failures < 3
    
    @property
    def auth_string(self) -> str:
        if self.username and self.password:
            return f"{self.username}:{self.password}@"
        return ""


@dataclass
class ScraperMetrics:
    """Scraper performance metrics."""
    requests_made: int = 0
    requests_success: int = 0
    requests_failed: int = 0
    bytes_downloaded: int = 0
    total_latency: float = 0
    captchas_solved: int = 0
    captchas_failed: int = 0
    proxy_rotations: int = 0
    blocks_detected: int = 0
    start_time: float = field(default_factory=time.time)
    
    @property
    def success_rate(self) -> float:
        total = self.requests_success + self.requests_failed
        return self.requests_success / total if total > 0 else 0
    
    @property
    def avg_latency(self) -> float:
        return self.total_latency / self.requests_made if self.requests_made > 0 else 0


class AntiDetection:
    """Anti-detection utilities for browser automation."""
    
    # Real browser fingerprints
    CHROME_VERSIONS = ["120.0.0.0", "119.0.0.0", "118.0.0.0", "117.0.0.0"]
    USER_AGENTS = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    ]
    VIEWPORTS = [
        {"width": 1920, "height": 1080},
        {"width": 1366, "height": 768},
        {"width": 1440, "height": 900},
        {"width": 1536, "height": 864},
    ]
    LOCALES = ["en-US", "en-GB", "en-CA", "en-AU"]
    TIMEZONES = ["America/Los_Angeles", "America/New_York", "Europe/London", "America/Chicago"]
    
    @classmethod
    def get_random_fingerprint(cls) -> Dict[str, Any]:
        return {
            "user_agent": random.choice(cls.USER_AGENTS),
            "viewport": random.choice(cls.VIEWPORTS),
            "locale": random.choice(cls.LOCALES),
            "timezone": random.choice(cls.TIMEZONES),
            "chrome_version": random.choice(cls.CHROME_VERSIONS),
        }
    
    @classmethod
    def get_stealth_script(cls) -> str:
        return """
        // Remove webdriver property
        Object.defineProperty(navigator, 'webdriver', {
            get: () => undefined
        });
        
        // Mock chrome
        window.chrome = {
            runtime: {},
            loadTimes: function() {},
            csi: function() {},
            app: {}
        };
        
        // Mock permissions
        const originalQuery = window.navigator.permissions.query;
        window.navigator.permissions.query = (parameters) => (
            parameters.name === 'notifications' ?
                Promise.resolve({ state: Notification.permission }) :
                originalQuery(parameters)
        );
        
        // Mock plugins
        Object.defineProperty(navigator, 'plugins', {
            get: () => [
                {name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer'},
                {name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai'},
                {name: 'Native Client', filename: 'internal-nacl-plugin'},
            ]
        });
        
        // Mock languages
        Object.defineProperty(navigator, 'languages', {
            get: () => ['en-US', 'en']
        });
        
        // Mock hardware concurrency
        Object.defineProperty(navigator, 'hardwareConcurrency', {
            get: () => 8
        });
        
        // Mock device memory
        Object.defineProperty(navigator, 'deviceMemory', {
            get: () => 8
        });
        
        // Mock screen
        Object.defineProperty(screen, 'colorDepth', { get: () => 24 });
        Object.defineProperty(screen, 'pixelDepth', { get: () => 24 });
        """


class ProxyManager:
    """Manages proxy pool with health checks and rotation."""
    
    def __init__(self, config: ProxyConfig):
        self.config = config
        self.proxies: List[ProxyInfo] = []
        self.current_index = 0
        self._lock = asyncio.Lock()
        self._health_check_task: Optional[asyncio.Task] = None
    
    async def initialize(self):
        """Load proxies from configured providers."""
        if not self.config.enabled:
            return
        
        # Load from providers
        for provider in self.config.providers:
            await self._load_provider(provider)
        
        # Add static proxies
        for ip in self.config.datacenter_ips:
            self.proxies.append(ProxyInfo(
                url=f"http://{ip}",
                is_residential=False,
            ))
        
        # Start health checks
        if self.proxies:
            self._health_check_task = asyncio.create_task(self._health_check_loop())
        
        logger.info(f"Proxy manager initialized with {len(self.proxies)} proxies")
    
    async def _load_provider(self, provider: str):
        """Load proxies from a provider."""
        # This would integrate with actual proxy APIs
        # For now, placeholder
        pass
    
    async def get_proxy(self, domain: str = "") -> Optional[ProxyInfo]:
        """Get next healthy proxy."""
        async with self._lock:
            if not self.proxies:
                return None
            
            # Filter healthy proxies not banned for this domain
            healthy = [
                p for p in self.proxies
                if p.is_healthy and domain not in p.banned_domains
            ]
            
            if not healthy:
                return None
            
            # Select based on strategy
            if self.config.rotation_strategy == "round_robin":
                proxy = healthy[self.current_index % len(healthy)]
                self.current_index += 1
            elif self.config.rotation_strategy == "random":
                proxy = random.choice(healthy)
            else:  # sticky_session - use same proxy for domain
                proxy = min(healthy, key=lambda p: p.failures)
            
            proxy.last_used = time.time()
            return proxy
    
    async def report_success(self, proxy: ProxyInfo, latency: float):
        """Report successful proxy use."""
        async with self._lock:
            proxy.failures = max(0, proxy.failures - 1)
            proxy.last_success = time.time()
            proxy.avg_latency = (proxy.avg_latency + latency) / 2
    
    async def report_failure(self, proxy: ProxyInfo, domain: str = "", banned: bool = False):
        """Report proxy failure."""
        async with self._lock:
            proxy.failures += 1
            if banned and domain:
                proxy.banned_domains.add(domain)
    
    async def _health_check_loop(self):
        """Periodic health checks."""
        while True:
            await asyncio.sleep(self.config.health_check_interval)
            await self._health_check()
    
    async def _health_check(self):
        """Check proxy health."""
        for proxy in self.proxies:
            if proxy.failures >= self.config.max_failures:
                continue
            
            try:
                start = time.time()
                # Simple HTTP check
                async with aiohttp.ClientSession() as session:
                    async with session.get(
                        "http://httpbin.org/ip",
                        proxy=proxy.url,
                        timeout=aiohttp.ClientTimeout(total=10),
                    ) as resp:
                        if resp.status == 200:
                            latency = time.time() - start
                            await self.report_success(proxy, latency)
                        else:
                            await self.report_failure(proxy)
            except Exception:
                await self.report_failure(proxy)
    
    async def close(self):
        if self._health_check_task:
            self._health_check_task.cancel()
            try:
                await self._health_check_task
            except asyncio.CancelledError:
                pass


class CaptchaSolver:
    """CAPTCHA solving with multiple provider support."""
    
    def __init__(self, config: CaptchaConfig):
        self.config = config
        self.session: Optional[ClientSession] = None
    
    async def initialize(self):
        if not self.config.enabled:
            return
        self.session = aiohttp.ClientSession()
        logger.info(f"CAPTCHA solver initialized: {self.config.provider}")
    
    async def solve_recaptcha_v2(
        self,
        site_key: str,
        page_url: str,
        invisible: bool = False,
    ) -> Optional[str]:
        """Solve reCAPTCHA v2."""
        if not self.config.enabled or not self.session:
            return None
        
        if self.config.provider == "2captcha":
            return await self._solve_2captcha("recaptcha", site_key, page_url, invisible)
        elif self.config.provider == "capsolver":
            return await self._solve_capsolver("recaptcha", site_key, page_url)
        
        return None
    
    async def solve_recaptcha_v3(
        self,
        site_key: str,
        page_url: str,
        action: str = "verify",
        min_score: float = 0.3,
    ) -> Optional[str]:
        """Solve reCAPTCHA v3."""
        if not self.config.enabled or not self.session:
            return None
        
        if self.config.provider == "2captcha":
            return await self._solve_2captcha("recaptchav3", site_key, page_url, action=action, min_score=min_score)
        elif self.config.provider == "capsolver":
            return await self._solve_capsolver("recaptchav3", site_key, page_url, action=action)
        
        return None
    
    async def solve_hcaptcha(
        self,
        site_key: str,
        page_url: str,
    ) -> Optional[str]:
        """Solve hCaptcha."""
        if not self.config.enabled or not self.session:
            return None
        
        if self.config.provider == "2captcha":
            return await self._solve_2captcha("hcaptcha", site_key, page_url)
        elif self.config.provider == "capsolver":
            return await self._solve_capsolver("hcaptcha", site_key, page_url)
        
        return None
    
    async def solve_turnstile(
        self,
        site_key: str,
        page_url: str,
    ) -> Optional[str]:
        """Solve Cloudflare Turnstile."""
        if not self.config.enabled or not self.session:
            return None
        
        if self.config.provider == "2captcha":
            return await self._solve_2captcha("turnstile", site_key, page_url)
        elif self.config.provider == "capsolver":
            return await self._solve_capsolver("turnstile", site_key, page_url)
        
        return None
    
    async def _solve_2captcha(
        self,
        captcha_type: str,
        site_key: str,
        page_url: str,
        **kwargs,
    ) -> Optional[str]:
        """Solve using 2Captcha API."""
        api_key = self.config.api_key
        if not api_key:
            return None
        
        # Submit captcha
        params = {
            "key": api_key,
            "method": captcha_type,
            "googlekey": site_key,
            "pageurl": page_url,
            "json": 1,
        }
        params.update(kwargs)
        
        try:
            async with self.session.post(
                "http://2captcha.com/in.php",
                data=params,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                result = await resp.json()
                
            if result.get("status") != 1:
                logger.error(f"2Captcha submit failed: {result}")
                return None
            
            captcha_id = result["request"]
            
            # Poll for result
            for _ in range(self.config.timeout // self.config.polling_interval):
                await asyncio.sleep(self.config.polling_interval)
                
                async with self.session.get(
                    "http://2captcha.com/res.php",
                    params={"key": api_key, "action": "get", "id": captcha_id, "json": 1},
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    result = await resp.json()
                
                if result.get("status") == 1:
                    return result["request"]
                elif result.get("request") != "CAPCHA_NOT_READY":
                    logger.error(f"2Captcha solve failed: {result}")
                    return None
            
            logger.error("2Captcha timeout")
            return None
            
        except Exception as e:
            logger.error(f"2Captcha error: {e}")
            return None
    
    async def _solve_capsolver(
        self,
        captcha_type: str,
        site_key: str,
        page_url: str,
        **kwargs,
    ) -> Optional[str]:
        """Solve using CapSolver API."""
        api_key = self.config.api_key
        if not api_key:
            return None
        
        task_types = {
            "recaptcha": "ReCaptchaV2TaskProxyLess",
            "recaptchav3": "ReCaptchaV3TaskProxyLess",
            "hcaptcha": "HCaptchaTaskProxyLess",
            "turnstile": "TurnstileTaskProxyLess",
        }
        
        task_type = task_types.get(captcha_type)
        if not task_type:
            return None
        
        try:
            # Create task
            async with self.session.post(
                "https://api.capsolver.com/createTask",
                json={
                    "clientKey": api_key,
                    "task": {
                        "type": task_type,
                        "websiteURL": page_url,
                        "websiteKey": site_key,
                        **kwargs,
                    },
                },
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                result = await resp.json()
            
            if result.get("errorId") != 0:
                logger.error(f"CapSolver create task failed: {result}")
                return None
            
            task_id = result["taskId"]
            
            # Poll for result
            for _ in range(self.config.timeout // self.config.polling_interval):
                await asyncio.sleep(self.config.polling_interval)
                
                async with self.session.post(
                    "https://api.capsolver.com/getTaskResult",
                    json={"clientKey": api_key, "taskId": task_id},
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    result = await resp.json()
                
                if result.get("status") == "ready":
                    return result["solution"]["gRecaptchaResponse"]
                elif result.get("status") == "failed":
                    logger.error(f"CapSolver solve failed: {result}")
                    return None
            
            logger.error("CapSolver timeout")
            return None
            
        except Exception as e:
            logger.error(f"CapSolver error: {e}")
            return None
    
    async def close(self):
        if self.session:
            await self.session.close()


class RateLimiter:
    """Domain-aware rate limiter with adaptive scaling."""
    
    def __init__(self, config: RateLimitConfig):
        self.config = config
        self.cache = None
        self.domain_buckets: Dict[str, Dict] = {}
        self.global_bucket: Dict = {}
    
    async def initialize(self):
        self.cache = await get_rate_limit_cache()
    
    async def acquire(self, domain: str = "", tokens: int = 1) -> bool:
        """Acquire rate limit tokens."""
        # Check domain limit
        if self.config.per_domain:
            allowed, info = await self.cache.check_rate_limit(
                f"domain:{domain}",
                int(self.config.requests_per_second * 2),  # Burst allowance
                60,
                tokens,
            )
            if not allowed:
                return False
        
        # Check global limit
        allowed, info = await self.cache.check_rate_limit(
            "global",
            int(self.config.requests_per_second * 10),
            60,
            tokens,
        )
        
        if not allowed and self.config.adaptive:
            # Reduce rate
            self.config.requests_per_second *= self.config.backoff_factor
            self.config.requests_per_second = max(
                self.config.requests_per_second,
                self.config.min_rps
            )
        
        return allowed
    
    async def release(self, domain: str = "", success: bool = True):
        """Release/adjust rate limit based on result."""
        if not self.config.adaptive:
            return
        
        # Track success rates per domain
        if domain not in self.domain_buckets:
            self.domain_buckets[domain] = {"success": 0, "total": 0}
        
        bucket = self.domain_buckets[domain]
        bucket["total"] += 1
        if success:
            bucket["success"] += 1
        
        # Adjust rate based on success rate
        if bucket["total"] >= self.config.window_size:
            success_rate = bucket["success"] / bucket["total"]
            
            if success_rate >= self.config.success_threshold:
                # Increase rate
                self.config.requests_per_second = min(
                    self.config.requests_per_second * 1.1,
                    self.config.max_rps
                )
            elif success_rate <= self.config.error_threshold:
                # Decrease rate
                self.config.requests_per_second = max(
                    self.config.requests_per_second * self.config.backoff_factor,
                    self.config.min_rps
                )
            
            # Reset bucket
            bucket["success"] = 0
            bucket["total"] = 0


class BaseScraper(ABC):
    """Base scraper with anti-bot evasion, proxy rotation, and CAPTCHA handling."""
    
    def __init__(
        self,
        company: Company,
        scraping_config: ScrapingConfig,
        browser_config: BrowserConfig,
        proxy_config: ProxyConfig,
        captcha_config: CaptchaConfig,
        rate_limit_config: RateLimitConfig,
    ):
        self.company = company
        self.scraping_config = scraping_config
        self.browser_config = browser_config
        self.proxy_config = proxy_config
        self.captcha_config = captcha_config
        self.rate_limit_config = rate_limit_config
        
        # Components
        self.proxy_manager = ProxyManager(proxy_config)
        self.captcha_solver = CaptchaSolver(captcha_config)
        self.rate_limiter = RateLimiter(rate_limit_config)
        self.anti_detection = AntiDetection()
        
        # State
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.playwright: Optional[Playwright] = None
        self.session: Optional[ClientSession] = None
        self.curl_session: Optional[curl_requests.AsyncSession] = None
        
        # Metrics
        self.metrics = ScraperMetrics()
        self.current_proxy: Optional[ProxyInfo] = None
        self.fingerprint: Dict[str, Any] = {}
        
        # Job tracking
        self.seen_urls: Set[str] = set()
        self.job_count = 0
        self.error_count = 0
    
    async def initialize(self):
        """Initialize scraper components."""
        await self.proxy_manager.initialize()
        await self.captcha_solver.initialize()
        await self.rate_limiter.initialize()
        await self._init_http_clients()
        await self._init_browser()
        self.fingerprint = self.anti_detection.get_random_fingerprint()
        logger.info(f"Scraper initialized for {self.company.name}")
    
    async def _init_http_clients(self):
        """Initialize HTTP clients."""
        # aiohttp for simple requests
        connector = TCPConnector(
            limit=self.scraping_config.max_concurrent_pages_per_company,
            limit_per_host=2,
            ttl_dns_cache=300,
            enable_cleanup_closed=True,
        )
        
        timeout = ClientTimeout(
            total=self.scraping_config.request_timeout,
            connect=10,
            sock_read=self.scraping_config.request_timeout,
        )
        
        self.session = ClientSession(
            connector=connector,
            timeout=timeout,
            headers=self._get_headers(),
            cookie_jar=aiohttp.CookieJar(unsafe=True),
        )
        
        # curl_cffi for TLS fingerprinting
        self.curl_session = curl_requests.AsyncSession(
            impersonate="chrome120",
            timeout=self.scraping_config.request_timeout,
        )
    
    def _get_headers(self) -> Dict[str, str]:
        """Get request headers with fingerprint."""
        fp = self.fingerprint
        return {
            "User-Agent": fp.get("user_agent", ""),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": f"{fp.get('locale', 'en-US')},en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Cache-Control": "max-age=0",
            "sec-ch-ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        }
    
    async def _init_browser(self):
        """Initialize Playwright browser."""
        if not self.browser_config.enabled:
            return
        
        self.playwright = await async_playwright().start()
        
        # Launch arguments
        args = self.browser_config.args + [
            f"--window-size={self.browser_config.viewport_width},{self.browser_config.viewport_height}",
            "--start-maximized",
        ]
        
        # Proxy
        proxy = None
        if self.proxy_config.enabled:
            self.current_proxy = await self.proxy_manager.get_proxy(self.company.domain)
            if self.current_proxy:
                proxy = {
                    "server": self.current_proxy.url,
                    "username": self.current_proxy.username,
                    "password": self.current_proxy.password,
                }
        
        self.browser = await self.playwright.chromium.launch(
            headless=self.browser_config.headless,
            args=args,
            proxy=proxy,
        )
        
        # Create context with fingerprint
        fp = self.fingerprint
        self.context = await self.browser.new_context(
            viewport=fp.get("viewport", {"width": 1920, "height": 1080}),
            locale=fp.get("locale", "en-US"),
            timezone_id=fp.get("timezone", "America/Los_Angeles"),
            user_agent=fp.get("user_agent"),
            bypass_csp=True,
            ignore_https_errors=True,
            java_script_enabled=True,
            has_touch=False,
            is_mobile=False,
            device_scale_factor=1,
            color_scheme="light",
            reduced_motion="reduce",
            forced_colors="none",
        )
        
        # Add stealth scripts
        await self.context.add_init_script(self.anti_detection.get_stealth_script())
        
        # Block resources if configured
        if self.browser_config.block_resources:
            await self.context.route(
                "**/*",
                lambda route: route.abort() if route.request.resource_type in self.browser_config.block_resources else route.continue_()
            )
    
    async def close(self):
        """Clean up resources."""
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
        if self.session:
            await self.session.close()
        if self.curl_session:
            await self.curl_session.close()
        await self.proxy_manager.close()
        await self.captcha_solver.close()
        
        logger.info(
            f"Scraper closed for {self.company.name}: "
            f"{self.metrics.requests_made} requests, "
            f"{self.metrics.success_rate:.1%} success, "
            f"{self.metrics.blocks_detected} blocks"
        )
    
    @abstractmethod
    async def discover_jobs(self) -> AsyncGenerator[Job, None]:
        """Discover and yield jobs."""
        pass
    
    @abstractmethod
    async def validate_company(self) -> bool:
        """Validate this scraper can handle the company."""
        pass
    
    # ========================================================================
    # HTTP METHODS
    # ========================================================================
    
    async def fetch(
        self,
        url: str,
        method: str = "GET",
        headers: Dict[str, str] = None,
        data: Any = None,
        params: Dict[str, str] = None,
        use_curl: bool = False,
        use_browser: bool = False,
        allow_redirects: bool = True,
    ) -> Optional[str]:
        """Fetch URL with anti-bot evasion."""
        # Rate limiting
        domain = urlparse(url).netloc
        if not await self.rate_limiter.acquire(domain):
            await asyncio.sleep(1)
            if not await self.rate_limiter.acquire(domain):
                return None
        
        # Try different methods in order
        for attempt in range(self.scraping_config.max_retries):
            try:
                if use_browser and self.browser_config.enabled:
                    return await self._fetch_with_browser(url)
                elif use_curl:
                    return await self._fetch_with_curl(url, method, headers, data, params)
                else:
                    return await self._fetch_with_aiohttp(url, method, headers, data, params, allow_redirects)
                    
            except Exception as e:
                logger.warning(f"Fetch attempt {attempt + 1} failed for {url}: {e}")
                self.metrics.requests_failed += 1
                
                # Check if we should retry
                if attempt < self.scraping_config.max_retries - 1:
                    backoff = min(
                        self.scraping_config.retry_backoff_base ** attempt,
                        self.scraping_config.retry_backoff_max
                    )
                    await asyncio.sleep(backoff + random.uniform(0, 1))
                    
                    # Rotate proxy on failure
                    if self.proxy_config.enabled:
                        await self._rotate_proxy()
                else:
                    return None
        
        return None
    
    async def _fetch_with_aiohttp(
        self,
        url: str,
        method: str,
        headers: Dict[str, str],
        data: Any,
        params: Dict[str, str],
        allow_redirects: bool,
    ) -> Optional[str]:
        """Fetch with aiohttp."""
        if not self.session:
            raise RuntimeError("Session not initialized")
        
        request_headers = self._get_headers()
        if headers:
            request_headers.update(headers)
        
        # Apply proxy
        proxy = None
        if self.proxy_config.enabled and self.current_proxy:
            proxy = self.current_proxy.url
        
        start = time.time()
        try:
            async with self.session.request(
                method,
                url,
                headers=request_headers,
                data=data,
                params=params,
                proxy=proxy,
                allow_redirects=allow_redirects,
                max_redirects=self.scraping_config.max_redirects,
                ssl=self.scraping_config.verify_ssl,
            ) as resp:
                self.metrics.requests_made += 1
                self.metrics.total_latency += time.time() - start
                
                if resp.status in self.scraping_config.retry_on_status:
                    raise aiohttp.ClientResponseError(
                        request_info=resp.request_info,
                        history=resp.history,
                        status=resp.status,
                        message=f"HTTP {resp.status}",
                    )
                
                if resp.status == 403 or resp.status == 429:
                    self.metrics.blocks_detected += 1
                    await self._handle_block(resp, url)
                    raise aiohttp.ClientResponseError(
                        request_info=resp.request_info,
                        history=resp.history,
                        status=resp.status,
                        message="Blocked",
                    )
                
                content = await resp.read()
                self.metrics.bytes_downloaded += len(content)
                
                if resp.status == 200:
                    self.metrics.requests_success += 1
                    await self.rate_limiter.release(domain, True)
                    if self.current_proxy:
                        await self.proxy_manager.report_success(self.current_proxy, time.time() - start)
                    return content.decode('utf-8', errors='replace')
                else:
                    await self.rate_limiter.release(domain, False)
                    return None
                    
        except asyncio.TimeoutError:
            self.metrics.requests_failed += 1
            raise
        except aiohttp.ClientError as e:
            self.metrics.requests_failed += 1
            raise
    
    async def _fetch_with_curl(
        self,
        url: str,
        method: str,
        headers: Dict[str, str],
        data: Any,
        params: Dict[str, str],
    ) -> Optional[str]:
        """Fetch with curl_cffi for TLS fingerprinting."""
        if not self.curl_session:
            raise RuntimeError("Curl session not initialized")
        
        request_headers = self._get_headers()
        if headers:
            request_headers.update(headers)
        
        proxy = None
        if self.proxy_config.enabled and self.current_proxy:
            proxy = self.current_proxy.url
        
        start = time.time()
        try:
            resp = await self.curl_session.request(
                method,
                url,
                headers=request_headers,
                data=data,
                params=params,
                proxy=proxy,
                allow_redirects=True,
                max_redirects=self.scraping_config.max_redirects,
                verify=self.scraping_config.verify_ssl,
                timeout=self.scraping_config.request_timeout,
            )
            
            self.metrics.requests_made += 1
            self.metrics.total_latency += time.time() - start
            
            if resp.status_code in self.scraping_config.retry_on_status:
                raise Exception(f"HTTP {resp.status_code}")
            
            if resp.status_code == 403 or resp.status_code == 429:
                self.metrics.blocks_detected += 1
                await self._handle_block(resp, url)
                raise Exception("Blocked")
            
            if resp.status_code == 200:
                self.metrics.requests_success += 1
                await self.rate_limiter.release(domain, True)
                return resp.text
            else:
                await self.rate_limiter.release(domain, False)
                return None
                
        except Exception as e:
            self.metrics.requests_failed += 1
            raise
    
    async def _fetch_with_browser(self, url: str) -> Optional[str]:
        """Fetch with Playwright browser."""
        if not self.context:
            raise RuntimeError("Browser context not initialized")
        
        page = await self.context.new_page()
        try:
            # Set extra headers
            await page.set_extra_http_headers(self._get_headers())
            
            # Navigate
            response = await page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=self.browser_config.navigation_timeout,
            )
            
            self.metrics.requests_made += 1
            
            if response and response.status in (403, 429):
                self.metrics.blocks_detected += 1
                await self._handle_block(response, url)
                return None
            
            # Wait for network idle
            if self.browser_config.wait_for_network_idle:
                try:
                    await page.wait_for_load_state("networkidle", timeout=30000)
                except:
                    pass
            
            # Wait after navigation
            await asyncio.sleep(self.browser_config.wait_after_navigation)
            
            # Handle CAPTCHA if present
            await self._handle_captcha(page)
            
            # Handle modals/cookies
            await self._handle_modals(page)
            
            content = await page.content()
            
            if response and response.status == 200:
                self.metrics.requests_success += 1
                return content
            else:
                return None
                
        finally:
            await page.close()
    
    async def _rotate_proxy(self):
        """Rotate to next proxy."""
        domain = self.company.domain
        old_proxy = self.current_proxy
        
        if old_proxy:
            await self.proxy_manager.report_failure(old_proxy, domain, banned=True)
        
        self.current_proxy = await self.proxy_manager.get_proxy(domain)
        self.metrics.proxy_rotations += 1
        
        # Recreate browser context with new proxy
        if self.browser and self.current_proxy:
            await self._recreate_browser_context()
        
        logger.info(f"Rotated proxy for {self.company.domain}")
    
    async def _recreate_browser_context(self):
        """Recreate browser context with new proxy."""
        if self.context:
            await self.context.close()
        
        proxy = {
            "server": self.current_proxy.url,
            "username": self.current_proxy.username,
            "password": self.current_proxy.password,
        }
        
        self.context = await self.browser.new_context(
            viewport=self.fingerprint.get("viewport", {"width": 1920, "height": 1080}),
            locale=self.fingerprint.get("locale", "en-US"),
            timezone_id=self.fingerprint.get("timezone", "America/Los_Angeles"),
            user_agent=self.fingerprint.get("user_agent"),
            bypass_csp=True,
            ignore_https_errors=True,
            proxy=proxy,
        )
        
        await self.context.add_init_script(self.anti_detection.get_stealth_script())
    
    async def _handle_block(self, response, url: str):
        """Handle blocking response."""
        logger.warning(f"Block detected for {url}: {response.status}")
        
        # Try CAPTCHA solving
        if self.captcha_config.enabled:
            await self._try_solve_captcha(url)
    
    async def _try_solve_captcha(self, url: str):
        """Attempt to solve CAPTCHA on page."""
        # This would be implemented per-site
        pass
    
    async def _handle_captcha(self, page: Page):
        """Detect and solve CAPTCHA on page."""
        # Check for reCAPTCHA
        recaptcha = await page.query_selector('iframe[src*="recaptcha"]')
        if recaptcha:
            site_key = await recaptcha.get_attribute("src")
            if site_key:
                import re
                match = re.search(r'k=([^&]+)', site_key)
                if match:
                    token = await self.captcha_solver.solve_recaptcha_v2(
                        match.group(1),
                        page.url,
                    )
                    if token:
                        await page.evaluate(f"""
                            document.getElementById('g-recaptcha-response').innerHTML = '{token}';
                            document.getElementById('g-recaptcha-response').style.display = 'block';
                        """)
                        self.metrics.captchas_solved += 1
                        return
        
        # Check for hCaptcha
        hcaptcha = await page.query_selector('iframe[src*="hcaptcha"]')
        if hcaptcha:
            # Similar solving logic
            pass
        
        # Check for Turnstile
        turnstile = await page.query_selector('iframe[src*="turnstile"]')
        if turnstile:
            # Similar solving logic
            pass
        
        self.metrics.captchas_failed += 1
    
    async def _handle_modals(self, page: Page):
        """Handle cookie banners, modals, etc."""
        modal_selectors = [
            '[role="dialog"] button:has-text("Accept")',
            '[role="dialog"] button:has-text("Accept All")',
            '[role="dialog"] button:has-text("I Agree")',
            '#onetrust-accept-btn-handler',
            '.cookie-accept',
            'button:has-text("Accept Cookies")',
            'button:has-text("Allow All")',
            '[aria-label="Close"]',
            '.modal-close',
            '.popup-close',
        ]
        
        for selector in modal_selectors:
            try:
                btn = await page.query_selector(selector)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(0.5)
                    break
            except:
                continue
    
    # ========================================================================
    # UTILITY METHODS
    # ========================================================================
    
    def _normalize_url(self, url: str, base: str = None) -> str:
        """Normalize URL."""
        if base:
            url = urljoin(base, url)
        parsed = urlparse(url)
        # Remove tracking params
        clean_params = {k: v for k, v in parse_qs(parsed.query).items() 
                       if not k.startswith(('utm_', 'ref', 'source', 'medium', 'campaign'))}
        query = "&".join(f"{k}={v[0]}" for k, v in clean_params.items())
        return parsed._replace(query=query).geturl()
    
    def _is_job_url(self, url: str) -> bool:
        """Check if URL is a job detail page."""
        url_lower = url.lower()
        
        exclude = [
            "/jobs$", "/jobs/$", "/careers$", "/careers/$",
            "/search", "/filter", "?page=", "&page=",
            "/page/", "sort=", "category=", "location=",
        ]
        
        for pattern in exclude:
            if pattern in url_lower:
                return False
        
        include = [
            "/job/", "/jobs/", "/career/", "/position/",
            "/opening/", "/vacancy/", "/requisition/",
            "/job-", "/posting/", "/role/",
        ]
        
        for pattern in include:
            if pattern in url_lower:
                return True
        
        return False
    
    def _create_job(self, **kwargs) -> Job:
        """Create Job with company info pre-filled."""
        return Job(
            company=self.company.name,
            company_domain=self.company.domain,
            source=self.source,
            **kwargs
        )
    
    @property
    @abstractmethod
    def source(self) -> JobSource:
        pass
    
    @property
    @abstractmethod
    def name(self) -> str:
        pass


# ============================================================================
# SCRAPER FACTORY
# ============================================================================

class ScraperFactory:
    """Factory for creating appropriate scraper instances."""
    
    _scrapers: Dict[JobSource, type] = {}
    
    @classmethod
    def register(cls, source: JobSource, scraper_class: type):
        cls._scrapers[source] = scraper_class
    
    @classmethod
    async def create(
        cls,
        company: Company,
        scraping_config: ScrapingConfig,
        browser_config: BrowserConfig,
        proxy_config: ProxyConfig,
        captcha_config: CaptchaConfig,
        rate_limit_config: RateLimitConfig,
    ) -> BaseScraper:
        """Create scraper for company."""
        # Determine source
        source = company.ats_platform
        if source == JobSource.UNKNOWN:
            # Try to detect from career URL
            source = await cls._detect_source(company.career_url)
        
        scraper_class = cls._scrapers.get(source)
        if not scraper_class:
            # Use generic scraper
            from .generic import GenericScraper
            scraper_class = GenericScraper
        
        scraper = scraper_class(
            company=company,
            scraping_config=scraping_config,
            browser_config=browser_config,
            proxy_config=proxy_config,
            captcha_config=captcha_config,
            rate_limit_config=rate_limit_config,
        )
        
        await scraper.initialize()
        return scraper
    
    @classmethod
    async def _detect_source(cls, url: str) -> JobSource:
        """Detect ATS platform from URL."""
        if not url:
            return JobSource.UNKNOWN
        
        url_lower = url.lower()
        
        if "greenhouse.io" in url_lower or "grnh.se" in url_lower:
            return JobSource.GREENHOUSE
        if "lever.co" in url_lower:
            return JobSource.LEVER
        if "myworkdayjobs.com" in url_lower:
            return JobSource.WORKDAY
        if "icims.com" in url_lower:
            return JobSource.ICIMs
        if "smartrecruiters.com" in url_lower:
            return JobSource.SMARTRECRUITERS
        if "bamboohr.com" in url_lower:
            return JobSource.BAMBOOHR
        if "jobvite.com" in url_lower:
            return JobSource.JOBVITE
        if "taleo.net" in url_lower:
            return JobSource.TALEO
        if "eightfold.ai" in url_lower:
            return JobSource.EIGHTFOLD
        if "phenompeople.com" in url_lower:
            return JobSource.PHENOM
        if "ashbyhq.com" in url_lower:
            return JobSource.ASHBY
        if "workable.com" in url_lower:
            return JobSource.WORKABLE
        if "recruitee.com" in url_lower:
            return JobSource.RECRUITEE
        if "teamtailor.com" in url_lower:
            return JobSource.TEAMTAILOR
        if "homerun.co" in url_lower:
            return JobSource.HOMERUN
        if "personio.de" in url_lower or "personio.com" in url_lower:
            return JobSource.PERSONIO
        if "comeet.com" in url_lower:
            return JobSource.COMEET
        if "freshworks.com" in url_lower:
            return JobSource.FRESHWORKS
        if "join.com" in url_lower:
            return JobSource.JOIN
        if "otto.de" in url_lower:
            return JobSource.OTTO
        
        return JobSource.CUSTOM