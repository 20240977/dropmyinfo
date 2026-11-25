"""SSE 이벤트 스트림 (구현설계서 8.4).

연결 시 Last-Event-ID 이후 이벤트를 DB에서 먼저 보내고, 이후 Redis 알림이 오면 DB에서 읽어 보낸다.
이벤트 내용의 기준은 PostgreSQL이므로 알림이 유실돼도 다음 알림·주기 확인 때 따라잡는다.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any

import redis.asyncio as aioredis
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

router = APIRouter(prefix="/api/v1")
CHANNEL = "dmi:events"
PING_EVERY = 15.0
BATCH = 200


async def fetch_after(engine: AsyncEngine, last: int) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT seq, type, payload FROM events WHERE seq > :s ORDER BY seq LIMIT :n"),
            {"s": last, "n": BATCH},
        )
        return [{"seq": r.seq, "type": r.type, "payload": r.payload} for r in rows]


async def latest_seq(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return int((await conn.execute(text("SELECT COALESCE(max(seq), 0) FROM events"))).scalar() or 0)


def format_sse(ev: dict[str, Any]) -> str:
    data = json.dumps(ev["payload"], ensure_ascii=False, default=str)
    return f"id: {ev['seq']}\nevent: {ev['type']}\ndata: {data}\n\n"


async def event_stream(
    request: Request, engine: AsyncEngine, redis_url: str | None, last: int
) -> AsyncIterator[str]:
    wake = asyncio.Event()
    sub_task: asyncio.Task[None] | None = None
    client = None
    if redis_url:
        client = aioredis.from_url(redis_url)

        async def listen() -> None:
            assert client is not None
            pubsub = client.pubsub()
            await pubsub.subscribe(CHANNEL)
            try:
                async for msg in pubsub.listen():
                    if msg.get("type") == "message":
                        wake.set()
            finally:
                with contextlib.suppress(Exception):
                    await pubsub.unsubscribe(CHANNEL)

        sub_task = asyncio.create_task(listen())
    try:
        yield "retry: 3000\n\n"
        while not await request.is_disconnected():
            events = await fetch_after(engine, last)
            for ev in events:
                last = ev["seq"]
                yield format_sse(ev)
            if len(events) == BATCH:
                continue
            wake.clear()
            try:
                await asyncio.wait_for(wake.wait(), timeout=PING_EVERY)
            except TimeoutError:
                yield ": ping\n\n"
    finally:
        if sub_task:
            sub_task.cancel()
        if client is not None:
            with contextlib.suppress(Exception):
                await client.aclose()


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    ctx = request.app.state.ctx
    engine: AsyncEngine = ctx.service("engine")
    header = request.headers.get("last-event-id") or request.query_params.get("after")
    last = int(header) if header and header.isdigit() else await latest_seq(engine)
    redis_url = ctx.services.get("redis_url")
    return StreamingResponse(
        event_stream(request, engine, redis_url, last),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
