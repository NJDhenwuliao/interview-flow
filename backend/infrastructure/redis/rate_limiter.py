import redis
import hashlib
from redis.backoff import NoBackoff
from redis.retry import Retry

from backend.core.config import Settings
from backend.core.errors import ApiError

# Single atomic counter + expiry, compatible with the user's RESP2 Redis.
RATE_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 or redis.call('TTL', KEYS[1]) < 0 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return {count, redis.call('TTL', KEYS[1])}
"""


class RateLimiter:
    def __init__(self, settings: Settings):
        self.prefix = settings.redis_prefix
        self.client = redis.Redis(
            host=settings.redis_host, port=settings.redis_port, db=settings.redis_db,
            password=settings.redis_password, ssl=settings.redis_tls, protocol=2,
            decode_responses=True, socket_connect_timeout=2, socket_timeout=2,
            retry=Retry(NoBackoff(), 0),
        )

    def check(self, scope: str, identifier: str, limit: int, window: int = 300) -> None:
        # No email or IP plaintext in keys. Hashes are still treated as private.
        digest = hashlib.sha256(identifier.encode()).hexdigest()
        try:
            count, ttl = self.client.eval(RATE_SCRIPT, 1, f"{self.prefix}:{scope}:{digest}", window)
        except redis.RedisError:
            # Authentication must not silently lose brute-force protection.
            raise ApiError(503, "RATE_SERVICE_UNAVAILABLE", "安全校验服务暂不可用，请稍后重试") from None
        if count > limit:
            raise ApiError(429, "RATE_LIMITED", "操作过于频繁，请稍后重试", {"Retry-After": str(max(ttl, 1))})

    def ping(self) -> bool:
        return bool(self.client.ping())

    def close(self) -> None:
        self.client.close()
