import time
from collections.abc import Callable
from functools import lru_cache

from fastapi import Request
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.errors import AppError


@lru_cache
def get_redis() -> "Redis[bytes]":
    return Redis.from_url(str(get_settings().redis_url), socket_timeout=1, socket_connect_timeout=1)


def rate_limit(scope: str, limit: Callable[[], int]) -> Callable[[Request], None]:
    """FastAPI dependency: fixed-window limit per client IP, shared across replicas via Redis.

    Fails open if Redis is unavailable: rate limiting protects the service but is not
    allowed to take it down.
    """

    def dependency(request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        window = int(time.time() // 60)
        key = f"ql:rl:{scope}:{client}:{window}"
        try:
            pipe = get_redis().pipeline()
            pipe.incr(key)
            pipe.expire(key, 61)
            count = int(pipe.execute()[0])
        except RedisError:
            return
        if count > limit():
            retry = 60 - int(time.time() % 60)
            raise AppError(429, "RATE_LIMITED", f"Too many requests; retry in {retry}s", {"retryAfter": retry})

    return dependency
