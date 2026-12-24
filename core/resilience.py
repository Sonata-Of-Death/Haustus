"""Network resilience and session ledger."""
import email.utils
import json
import os
import random
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

import requests

from .logging_utils import get_logger

logger = get_logger(__name__)


class CircuitBreakerTrippedException(Exception):
    """Raised when the circuit breaker is OPEN to protect against account bans."""
    pass


@dataclass
class DownloadResult:
    """Structured outcome for a single download item."""

    status: str
    reason_code: str = ""
    reason_detail: str = ""
    retryable: bool = False
    filepath: Optional[str] = None
    used_cookies: bool = False


_ERROR_RULES: tuple[tuple[str, tuple[str, ...], str, bool], ...] = (
    (
        "RATE_LIMITED_429",
        ("http error 429", "429", "too many requests", "rate limit", "ratelimit"),
        "Rate limited by platform (HTTP 429)",
        True,
    ),
    (
        "NETWORK_TIMEOUT",
        (
            "timed out",
            "timeout",
            "getaddrinfo",
            "connection reset",
            "connection aborted",
            "connection refused",
            "network is unreachable",
            "ssl",
            "eof occurred",
            "transport",
            "read timed out",
            "temporarily unavailable",
        ),
        "Network timeout or connection dropped",
        True,
    ),
    (
        "SERVER_5XX",
        ("http error 500", "http error 502", "http error 503", "http error 504", "bad gateway", "service unavailable"),
        "Platform server error (HTTP 5xx)",
        True,
    ),
    (
        "AUTH_REQUIRED",
        (
            "login required",
            "sign in to confirm",
            "sign in",
            "private video",
            "private account",
            "members-only",
            "age-restricted",
            "confirm your age",
            "http error 401",
            "unauthorized",
            "authentication required",
            "requested content is not available, rate-limit reached or login required",
        ),
        "Authentication or login required",
        False,
    ),
    (
        "COOKIE_EXPIRED",
        ("cookies are no longer valid", "session expired", "invalid cookie", "csrf"),
        "Saved session/cookies expired or rejected",
        False,
    ),
    (
        "GEO_BLOCKED",
        ("not available in your country", "geo-restricted", "blocked in your country"),
        "Content is geo-restricted in your region",
        False,
    ),
    (
        "UNAVAILABLE_DELETED",
        (
            "video unavailable",
            "has been removed",
            "deleted",
            "account terminated",
            "copyright",
            "this post isn't available",
            "post unavailable",
            "no longer available",
            "404",
        ),
        "Content unavailable, private, or deleted",
        False,
    ),
    (
        "CDN_403_TRANSIENT",
        ("http error 403", "403 forbidden", "403"),
        "Access denied or expired CDN URL (HTTP 403)",
        True,
    ),
    (
        "FORMAT_UNAVAILABLE",
        ("requested format is not available", "no video formats found", "no suitable format"),
        "Requested media format unavailable",
        False,
    ),
    (
        "FFMPEG_ERROR",
        ("ffmpeg", "postprocessing", "ffprobe", "conversion failed"),
        "FFmpeg processing or merge error",
        False,
    ),
)


def classify_error(message: str) -> tuple[str, str, bool]:
    """Classify an error string into (reason_code, human_summary, is_retryable)."""
    raw = str(message or "").strip()
    low = raw.lower()
    if not low:
        return ("UNKNOWN", "Download failed without detailed error message", False)
    for code, keywords, summary, retryable in _ERROR_RULES:
        if any(kw in low for kw in keywords):
            return (code, summary, retryable)
    short = raw.splitlines()[0][:120]
    return ("UNKNOWN", short, False)


def is_auth_fallback_trigger(reason_code: str, message: str = "") -> bool:
    """Return True if an anonymous failure should silently fall back to platform cookies."""
    if reason_code in ("AUTH_REQUIRED", "COOKIE_EXPIRED", "CDN_403_TRANSIENT", "RATE_LIMITED_429", "UNAVAILABLE_DELETED"):
        return True
    low = str(message or "").lower()
    return any(
        tok in low
        for tok in ("login", "sign in", "private", "401", "403", "429", "age", "not available", "empty media", "rate-limit")
    )

class AdaptiveNetworkManager:
    """Network manager with retry backoff."""

    def __init__(
        self,
        base_delay: float = 1.5,
        max_delay: float = 60.0,
        max_retries: int = 5,
        circuit_threshold: int = 4,
        circuit_cooldown: float = 120.0
    ):
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.max_retries = max_retries
        self.circuit_threshold = circuit_threshold
        self.circuit_cooldown = circuit_cooldown

        self.consecutive_rate_limits = 0
        self.circuit_state = "CLOSED"  # State can be CLOSED, OPEN, or HALF-OPEN.
        self.circuit_tripped_time = 0.0
        self.latency_ema = 0.4  # Exponential moving average of request latency in seconds.

    def _calculate_backoff_sleep(self, attempt: int) -> float:
        """Full Jitter formula: uniform(0.5 * capped, capped)."""
        exponential = self.base_delay * (2 ** attempt)
        capped = min(self.max_delay, exponential)
        return random.uniform(0.5 * capped, capped)

    def _parse_retry_after(self, response: requests.Response) -> Optional[float]:
        """Parses standard HTTP Retry-After header if present."""
        val = response.headers.get("Retry-After")
        if not val:
            return None

        # Integer seconds format.
        if val.isdigit():
            return max(1.0, float(val))

        # RFC 2822 date format.
        try:
            target_dt = email.utils.parsedate_to_datetime(val)
            if target_dt.tzinfo is None:
                target_dt = target_dt.replace(tzinfo=timezone.utc)
            now_dt = datetime.now(timezone.utc)
            delta = (target_dt - now_dt).total_seconds()
            return max(1.0, delta)
        except Exception:
            logger.debug("Suppressed error in _parse_retry_after", exc_info=True)
            return None

    def record_success(self, duration: float):
        """Update metrics on successful network response."""
        self.consecutive_rate_limits = 0
        if self.circuit_state == "HALF-OPEN":
            self.circuit_state = "CLOSED"
        self.latency_ema = 0.2 * duration + 0.8 * self.latency_ema

    def record_failure(self, is_rate_limit: bool):
        """Update circuit breaker on failure."""
        if is_rate_limit:
            self.consecutive_rate_limits += 1
            if self.consecutive_rate_limits >= self.circuit_threshold:
                self.circuit_state = "OPEN"
                self.circuit_tripped_time = time.time()

    def check_circuit(self):
        """Verify circuit breaker state before executing."""
        if self.circuit_state == "OPEN":
            elapsed = time.time() - self.circuit_tripped_time
            if elapsed > self.circuit_cooldown:
                self.circuit_state = "HALF-OPEN"
            else:
                remaining = self.circuit_cooldown - elapsed
                raise CircuitBreakerTrippedException(
                    f"[CIRCUIT_OPEN] Rate limit protection active. Cooling down for {remaining:.1f}s."
                )

    def pace_request(self):
        """Dynamic inter-request delay influenced by rolling server latency."""
        jitter = random.uniform(0.85, 1.25)
        delay = (self.base_delay + (self.latency_ema * 0.4)) * jitter
        time.sleep(delay)

    def execute(self, request_fn: Callable[[], requests.Response]) -> requests.Response:
        """Executes a request callable with resilience wrapping."""
        self.check_circuit()

        for attempt in range(1, self.max_retries + 1):
            t0 = time.time()
            try:
                self.pace_request()
                resp = request_fn()
                dur = time.time() - t0

                if resp.status_code in (429, 403, 503):
                    is_429 = resp.status_code == 429
                    self.record_failure(is_rate_limit=is_429)
                    self.check_circuit()

                    retry_after = self._parse_retry_after(resp)
                    sleep_time = retry_after if retry_after else self._calculate_backoff_sleep(attempt)

                    if attempt < self.max_retries:
                        time.sleep(sleep_time)
                        continue
                    return resp

                if resp.status_code == 200:
                    self.record_success(dur)
                    return resp

                return resp

            except (requests.ConnectionError, requests.Timeout, requests.RequestException):
                self.record_failure(is_rate_limit=False)
                if attempt < self.max_retries:
                    sleep_time = self._calculate_backoff_sleep(attempt)
                    time.sleep(sleep_time)
                else:
                    raise

        raise RuntimeError("[NETWORK_EXHAUSTED] Maximum retries exceeded across backoff attempts.")


class SessionCheckpointLedger:
    """Ledger tracking download progress."""

    def __init__(self, checkpoint_path: str = ".download_checkpoint.json"):
        self.path = os.path.abspath(checkpoint_path)
        self._lock = threading.Lock()
        self.state: Dict[str, Any] = {
            "version": 1,
            "created_at": time.time(),
            "updated_at": time.time(),
            "pagination_cursor": None,
            "pending_urls": [],
            "completed_ids": [],
            "completed_urls": [],
            "failed_records": {},  # {url: {"error": str, "attempts": int, "retry_at": float}}
        }
        self.load()

    def load(self):
        """Load state from disk if present."""
        with self._lock:
            if os.path.isfile(self.path):
                try:
                    with open(self.path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                        if isinstance(loaded, dict):
                            self.state = loaded
                except Exception:
                    logger.debug("Suppressed error in SessionCheckpointLedger.load", exc_info=True)
            self.state.setdefault("completed_urls", [])

    def _save_unlocked(self):
        """Atomically persist state to disk while caller holds self._lock."""
        self.state["updated_at"] = time.time()
        dir_name = os.path.dirname(self.path) or "."
        os.makedirs(dir_name, exist_ok=True)

        fd, tmp_file = tempfile.mkstemp(dir=dir_name, prefix=".chk_tmp_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=2)
            os.replace(tmp_file, self.path)
        except Exception:
            logger.debug("Suppressed error in SessionCheckpointLedger._save_unlocked", exc_info=True)
            if os.path.exists(tmp_file):
                os.remove(tmp_file)

    def save(self):
        """Atomically persist state to disk via write-then-rename."""
        with self._lock:
            self._save_unlocked()

    def initialize_batch(self, urls: List[str]):
        """Register a new list of URLs to process."""
        with self._lock:
            completed_ids = set(self.state.get("completed_ids", []))
            completed_urls = set(self.state.get("completed_urls", []))
            current_pending = set(self.state.get("pending_urls", []))
            for u in urls:
                u_clean = u.strip()
                if (
                    u_clean
                    and u_clean not in completed_ids
                    and u_clean not in completed_urls
                    and u_clean not in current_pending
                ):
                    self.state["pending_urls"].append(u_clean)
                    current_pending.add(u_clean)
            self._save_unlocked()

    def mark_completed(self, item_id: str, url: str):
        """Mark an item as successfully downloaded."""
        with self._lock:
            if item_id and item_id not in self.state["completed_ids"]:
                self.state["completed_ids"].append(item_id)
            completed_urls = self.state.setdefault("completed_urls", [])
            if url and url not in completed_urls:
                completed_urls.append(url)
            if url in self.state["pending_urls"]:
                self.state["pending_urls"].remove(url)
            self.state["failed_records"].pop(url, None)
            self._save_unlocked()

    def mark_failed(self, url: str, error_msg: str, retry_delay: float = 45.0):
        """Record an item failure with backoff retry timestamp."""
        with self._lock:
            record = self.state["failed_records"].get(url, {"attempts": 0})
            record["attempts"] += 1
            record["error"] = error_msg
            record["retry_at"] = time.time() + retry_delay
            self.state["failed_records"][url] = record
            self._save_unlocked()

    def update_pagination_cursor(self, cursor: Optional[str]):
        """Persist API feed pagination cursor (e.g. Instagram max_id)."""
        with self._lock:
            self.state["pagination_cursor"] = cursor
            self._save_unlocked()

    def get_pending_queue(self) -> List[str]:
        """Return URLs eligible for processing right now."""
        with self._lock:
            now = time.time()
            queue = list(self.state.get("pending_urls", []))

            # Include retriable failures whose delay has elapsed.
            for url, record in self.state.get("failed_records", {}).items():
                if now >= record.get("retry_at", 0) and record.get("attempts", 0) < 4:
                    if url not in queue:
                        queue.append(url)
            return queue


class ProxyNode:
    """Represents a proxy endpoint with health and latency metrics."""
    def __init__(self, raw_url: str):
        self.url = raw_url.strip()
        self.is_healthy = True
        self.latency = 999.0
        self.failures = 0
        self.quarantine_until = 0.0

    def to_requests_dict(self) -> Dict[str, str]:
        return {"http": self.url, "https": self.url}

class ResilientProxyPool:
    """Proxy pool manager with health checks."""

    def __init__(self, proxy_list: List[str], probe_target: str = "https://www.instagram.com/robots.txt"):
        self.nodes = [ProxyNode(p) for p in proxy_list if p.strip()]
        self.probe_target = probe_target
        self.index = 0

    def probe_node(self, node: ProxyNode) -> bool:
        """Probe proxy connectivity and record latency."""
        try:
            t0 = time.time()
            resp = requests.get(
                self.probe_target,
                proxies=node.to_requests_dict(),
                timeout=8,
                headers={"User-Agent": "Mozilla/5.0"}
            )
            if resp.status_code == 200:
                node.latency = time.time() - t0
                node.is_healthy = True
                node.failures = 0
                return True
        except Exception:
            logger.debug("Suppressed error in ResilientProxyPool.probe_node", exc_info=True)

        node.failures += 1
        node.is_healthy = False
        node.quarantine_until = time.time() + (45.0 * (2 ** min(node.failures, 4)))
        return False

    def get_proxy(self) -> Optional[ProxyNode]:
        """Get next available healthy proxy via round-robin."""
        now = time.time()
        healthy = []
        for n in self.nodes:
            if not n.is_healthy and now >= n.quarantine_until:
                self.probe_node(n)
            if n.is_healthy:
                healthy.append(n)

        if not healthy:
            return None

        self.index = (self.index + 1) % len(healthy)
        return healthy[self.index]

    def report_failure(self, node: ProxyNode):
        """Immediately quarantine failing proxy."""
        node.failures += 1
        node.is_healthy = False
        node.quarantine_until = time.time() + (45.0 * (2 ** min(node.failures, 4)))
