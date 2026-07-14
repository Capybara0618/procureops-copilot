from __future__ import annotations

from collections import defaultdict, deque
import hashlib
from threading import Lock
from time import time


class LoginRateLimiter:
    def __init__(self, *, redis_url: str, max_attempts: int = 5, window_seconds: int = 300) -> None:
        self.redis_url = redis_url.strip()
        self.max_attempts = max(int(max_attempts), 1)
        self.window_seconds = max(int(window_seconds), 1)
        self._redis = None
        self._memory: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def retry_after(self, identity: str) -> int:
        key = self._key(identity)
        redis_client = self._redis_client()
        if redis_client is not None:
            try:
                count = int(redis_client.get(key) or 0)
                return max(int(redis_client.ttl(key) or 1), 1) if count >= self.max_attempts else 0
            except Exception:
                self._redis = None
        now = time()
        with self._lock:
            attempts = self._memory[key]
            self._trim(attempts, now)
            if len(attempts) < self.max_attempts:
                return 0
            return max(int(self.window_seconds - (now - attempts[0])), 1)

    def record_failure(self, identity: str) -> None:
        key = self._key(identity)
        redis_client = self._redis_client()
        if redis_client is not None:
            try:
                count = redis_client.incr(key)
                if count == 1:
                    redis_client.expire(key, self.window_seconds)
                return
            except Exception:
                self._redis = None
        now = time()
        with self._lock:
            attempts = self._memory[key]
            self._trim(attempts, now)
            attempts.append(now)

    def reset(self, identity: str) -> None:
        key = self._key(identity)
        redis_client = self._redis_client()
        if redis_client is not None:
            try:
                redis_client.delete(key)
            except Exception:
                self._redis = None
        with self._lock:
            self._memory.pop(key, None)

    def _redis_client(self):
        if not self.redis_url:
            return None
        if self._redis is not None:
            return self._redis
        try:
            import redis

            self._redis = redis.Redis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=0.25,
                socket_timeout=0.25,
            )
            self._redis.ping()
        except Exception:
            self._redis = None
        return self._redis

    def _trim(self, attempts: deque[float], now: float) -> None:
        threshold = now - self.window_seconds
        while attempts and attempts[0] <= threshold:
            attempts.popleft()

    @staticmethod
    def _key(identity: str) -> str:
        digest = hashlib.sha256(identity.strip().lower().encode("utf-8")).hexdigest()
        return f"procureops:auth:failures:{digest}"
