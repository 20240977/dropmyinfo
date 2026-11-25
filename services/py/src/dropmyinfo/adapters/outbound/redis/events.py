"""이벤트 알림: 커밋 뒤 Redis 채널에 '새 이벤트 있음'만 알린다. 내용은 PostgreSQL events에서 읽는다 (설계서 8.4)."""

from __future__ import annotations

import contextlib

import redis

CHANNEL = "dmi:events"


class RedisEventNotifier:
    def __init__(self, url: str) -> None:
        self._client = redis.Redis.from_url(url)

    def notify(self) -> None:
        with contextlib.suppress(redis.RedisError):
            self._client.publish(CHANNEL, "1")


class NullNotifier:
    def notify(self) -> None:
        return None
