"""Dramatiq 브로커 설정. Redis는 전달 수단이고 작업 상태의 기준은 PostgreSQL이다(D-IMP-04)."""

from __future__ import annotations

import os

import dramatiq
from dramatiq.brokers.redis import RedisBroker

broker = RedisBroker(url=os.environ.get("DMI_REDIS_URL", "redis://redis:6379/0"))
dramatiq.set_broker(broker)
