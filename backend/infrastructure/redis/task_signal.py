"""Disposable wake-up hint only. PostgreSQL remains the durable queue."""

import redis


class TaskSignal:
    def __init__(self, settings, purpose="extraction"):
        if purpose not in ("extraction", "answer", "retrieval", "interview", "study"):
            raise ValueError("Unknown task purpose")
        self.key = f"interviewflow:{settings.environment}:v1:{purpose}:wake"
        self.client = redis.Redis(
            host=settings.redis_host, port=settings.redis_port, db=settings.redis_db,
            password=settings.redis_password, ssl=settings.redis_tls, protocol=2,
            socket_connect_timeout=1, socket_timeout=2,
        )

    def wake(self):
        try:
            self.client.set(self.key, "1", ex=60)
        except redis.RedisError:
            pass  # A committed job must not appear to have failed because a hint was lost.

    def pending(self):
        try:
            return bool(self.client.delete(self.key))
        except redis.RedisError:
            return False

    def close(self):
        self.client.close()
