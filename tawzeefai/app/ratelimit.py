"""Login throttling: a small in-memory limiter that slows down password guessing.

It counts FAILED attempts per (email, client IP) inside a sliding window and refuses more attempts with 429 +
Retry-After. Successful logins clear the counter. Disabled when APP_ENV=test so the suite can log in freely.

Scope: one process. A multi-worker deployment should put a shared store (Redis, the database) behind
`LoginRateLimiter`; the interface is small on purpose so that swap is local.
"""
import math
import threading
import time


class LoginRateLimiter:
    def __init__(self, max_attempts: int = 10, window_seconds: int = 300, clock=time.monotonic):
        self.max_attempts = max(1, max_attempts)
        self.window_seconds = max(1, window_seconds)
        self._clock = clock
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list[float]:
        hits = [stamp for stamp in self._hits.get(key, []) if now - stamp < self.window_seconds]
        if hits:
            self._hits[key] = hits
        else:
            self._hits.pop(key, None)
        return hits

    def retry_after(self, key: str) -> int:
        """Seconds the caller must wait, or 0 when the attempt is allowed."""
        with self._lock:
            now = self._clock()
            hits = self._prune(key, now)
            if len(hits) < self.max_attempts:
                return 0
            oldest = min(hits)
            return max(1, math.ceil(self.window_seconds - (now - oldest)))

    def fail(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            hits = self._prune(key, now)
            hits.append(now)
            self._hits[key] = hits
            if len(self._hits) > 10_000:  # never let the counter itself become the problem
                self._hits = {k: v for k, v in self._hits.items() if now - max(v) < self.window_seconds}

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = LoginRateLimiter()
