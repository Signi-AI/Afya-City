import hashlib
import logging
import uuid
from functools import lru_cache

import redis
from fastapi import HTTPException, Request, status

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_INCREMENT_WITH_TTL_LUA = """
local count = redis.call("INCR", KEYS[1])
if count == 1 or redis.call("TTL", KEYS[1]) < 0 then
    redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1]))
end
return count
"""


def extract_client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def build_login_rate_limit_key(client_ip: str, normalized_identifier: str) -> str:
    identifier_hash = hashlib.sha256(normalized_identifier.encode("utf-8")).hexdigest()
    return f"auth_rl:login:{client_ip}:{identifier_hash}"


def build_totp_rate_limit_key(user_id: uuid.UUID) -> str:
    return f"auth_rl:totp:{user_id}"


@lru_cache(maxsize=4)
def get_rate_limit_redis_client(redis_url: str) -> redis.Redis:
    return redis.Redis.from_url(
        redis_url,
        socket_connect_timeout=2,
        socket_timeout=2,
        decode_responses=True,
    )


class AuthRateLimiter:
    def __init__(
        self,
        *,
        redis_client: redis.Redis | None = None,
        max_attempts: int | None = None,
        window_seconds: int | None = None,
    ) -> None:
        if max_attempts is not None and max_attempts < 1:
            raise ValueError("max_attempts must be >= 1.")
        if window_seconds is not None and window_seconds < 1:
            raise ValueError("window_seconds must be >= 1.")
        self._redis_client = redis_client
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds

    @property
    def max_attempts(self) -> int:
        if self._max_attempts is not None:
            return self._max_attempts
        return get_settings().auth_rate_limit_max_attempts

    @property
    def window_seconds(self) -> int:
        if self._window_seconds is not None:
            return self._window_seconds
        return get_settings().auth_rate_limit_window_seconds

    def _get_client(self) -> redis.Redis:
        if self._redis_client is not None:
            return self._redis_client
        return get_rate_limit_redis_client(get_settings().redis_url)

    def check_allowed(self, key: str) -> None:
        try:
            client = self._get_client()
            raw_count = client.get(key)
            if raw_count is None:
                return
            attempts = int(raw_count)
            if attempts < self.max_attempts:
                return
            ttl = client.ttl(key)
            retry_after = ttl if isinstance(ttl, int) and ttl > 0 else self.window_seconds
        except (redis.RedisError, ValueError):
            # Fail open on transient Redis outage so clinic reporting is not blocked.
            logger.warning("Auth rate limiter Redis check unavailable; skipping enforcement.")
            return

        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed authentication attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    def record_failure(self, key: str) -> int:
        try:
            client = self._get_client()
            count = client.eval(_INCREMENT_WITH_TTL_LUA, 1, key, self.window_seconds)
            return int(count)
        except redis.RedisError:
            logger.warning("Auth rate limiter Redis increment unavailable.")
            return 0

    def clear(self, key: str) -> None:
        try:
            client = self._get_client()
            client.delete(key)
        except redis.RedisError:
            logger.warning("Auth rate limiter Redis clear unavailable.")


_default_rate_limiter = AuthRateLimiter()


def get_auth_rate_limiter() -> AuthRateLimiter:
    return _default_rate_limiter
