"""Thread-safe in-process sliding-window rate limiter.

For multi-process/multi-node production deployments, swap storage with Redis.
"""

from collections import deque
from functools import wraps
import math
import threading
import time
from flask import jsonify, request


class SlidingWindowRateLimiter:
    def __init__(self):
        self._lock = threading.Lock()
        self._buckets = {}

    def check(self, key, limit, window_seconds):
        """Return (allowed: bool, retry_after_seconds: int)."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._buckets.get(key)
            if dq is None:
                dq = deque()
                self._buckets[key] = dq

            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(dq) >= limit:
                retry_after = max(1, int(math.ceil(dq[0] + window_seconds - now)))
                return False, retry_after

            dq.append(now)
            return True, 0

    def reset(self):
        """Clear all buckets (useful between automated tests)."""
        with self._lock:
            self._buckets.clear()


limiter = SlidingWindowRateLimiter()


def get_client_ip():
    """Return remote IP address without blindly trusting spoofed proxy headers."""
    return request.remote_addr or "unknown"


def rate_limit(scope, max_requests, window_seconds, key_func=None):
    """Apply sliding-window rate limiting to a Flask route."""

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            extra = key_func() if key_func else get_client_ip()
            key = f"{scope}:{extra}"
            allowed, retry_after = limiter.check(key, max_requests, window_seconds)
            if not allowed:
                resp = jsonify({
                    "error": "Too many requests. Please try again later.",
                    "status_code": 429,
                    "retry_after_seconds": retry_after,
                })
                resp.status_code = 429
                resp.headers["Retry-After"] = str(retry_after)
                return resp
            return func(*args, **kwargs)

        return wrapper

    return decorator
