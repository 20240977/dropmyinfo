"""작업 큐 어댑터: Dramatiq 메시지를 Redis에 넣는다. 작업 상태 기준은 PostgreSQL (D-IMP-04)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import dramatiq
from dramatiq import Message

ACTOR = "process_item"
QUEUE = "default"


class DramatiqJobQueue:
    def __init__(self, broker: dramatiq.Broker) -> None:
        self._broker = broker

    def enqueue(self, job_id: UUID, step: str, delay_ms: int = 0) -> None:
        msg: Message[Any] = Message(
            queue_name=QUEUE,
            actor_name=ACTOR,
            args=(str(job_id), step),
            kwargs={},
            options={},
        )
        self._broker.enqueue(msg, delay=delay_ms or None)


class RecordingJobQueue:
    """테스트·게이트 모드용: 넣은 작업을 기록만 한다."""

    def __init__(self) -> None:
        self.items: list[tuple[UUID, str, int]] = []

    def enqueue(self, job_id: UUID, step: str, delay_ms: int = 0) -> None:
        self.items.append((job_id, step, delay_ms))
