"""AI 연결·동의·전송 통제 (Phase 27, 구현설계서 12.2, FR-AI-008~010, NFR-SEC-004·005).

- 자동 분석(백그라운드 전송)은 사용자가 켜기 전까지 꺼져 있다 (FR-AI-009).
- 질문마다 확인(DLG-EXTERNAL-001)이 켜져 있으면 확인 없이 보내지 않는다.
- 민감 자료는 자료별로 허용하기 전에는 보내지 않는다 (FR-AI-010).
- 보낼 때마다 원문 없이 목적·자료·청크 수·글자 수·모델·결과를 남긴다 (NFR-SEC-005).
- 브리지·ChatGPT가 멈춰도 로컬 저장·검색은 영향이 없다 (FR-AI-008): 여기서 나는 오류는 AI 기능에만 전달된다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from dropmyinfo.application.ports.ai import AiError, GenerativeAI

Purpose = Literal["question", "compare", "background_analysis", "reanalysis"]

DEFAULT_SETTINGS: dict[str, bool] = {"background_analysis": False, "confirm_each_question": True}
USAGE_URL = "https://chatgpt.com/settings/usage"


@dataclass(frozen=True)
class SendPreview:
    item_count: int
    chunk_count: int
    char_count: int
    sensitive_items: list[dict[str, str]]  # 아직 허용하지 않은 민감 자료 (id, title)
    allowed_sensitive_count: int


class AiRepository(Protocol):
    async def get_settings(self) -> dict[str, Any]: ...

    async def put_settings(self, values: dict[str, Any], now: datetime) -> None: ...

    async def preview(self, item_ids: list[UUID], chunk_ids: list[UUID] | None) -> SendPreview: ...

    async def record(
        self,
        purpose: str,
        item_ids: list[UUID],
        chunk_count: int,
        char_count: int,
        model: str | None,
        outcome: str,
        now: datetime,
    ) -> None: ...

    async def transmissions(self, limit: int) -> list[dict[str, Any]]: ...

    async def set_ai_allowed(self, item_id: UUID, allowed: bool, now: datetime) -> bool: ...


class AiService:
    def __init__(self, ai: GenerativeAI, repo: AiRepository, clock: Callable[[], datetime]) -> None:
        self._ai = ai
        self._repo = repo
        self._clock = clock

    async def settings(self) -> dict[str, bool]:
        saved = await self._repo.get_settings()
        return {k: bool(saved.get(k, v)) for k, v in DEFAULT_SETTINGS.items()}

    async def update_settings(self, patch: dict[str, Any]) -> dict[str, bool]:
        clean = {k: bool(v) for k, v in patch.items() if k in DEFAULT_SETTINGS and isinstance(v, bool)}
        if clean:
            await self._repo.put_settings(clean, self._clock())
        return await self.settings()

    async def status(self) -> dict[str, Any]:
        st = await self._ai.status()
        return {
            "status": st.status,
            "sharing": st.sharing,
            "account_label": st.account_label,
            "model": st.model,
            "settings": await self.settings(),
            "usage_url": USAGE_URL,
        }

    async def preview(self, item_ids: list[UUID], chunk_ids: list[UUID] | None = None) -> SendPreview:
        return await self._repo.preview(item_ids, chunk_ids)

    async def authorize_send(
        self, purpose: Purpose, item_ids: list[UUID], chunk_ids: list[UUID] | None, confirmed: bool
    ) -> SendPreview:
        """보내도 되는지 확인한다. 안 되면 AiError(AI_CONSENT_REQUIRED·AI_SENSITIVE_BLOCKED)."""
        settings = await self.settings()
        if purpose == "background_analysis" and not settings["background_analysis"]:
            raise AiError(
                "AI_CONSENT_REQUIRED", "자동 분석이 꺼져 있습니다. 설정 > AI에서 켜야 자료를 보냅니다.", 409
            )
        if purpose != "background_analysis" and settings["confirm_each_question"] and not confirmed:
            raise AiError("AI_CONSENT_REQUIRED", "ChatGPT로 보낼 범위를 확인해 주세요.", 409)
        preview = await self._repo.preview(item_ids, chunk_ids)
        if preview.sensitive_items:
            names = ", ".join(i["title"] for i in preview.sensitive_items[:3])
            raise AiError(
                "AI_SENSITIVE_BLOCKED",
                f"민감 정보가 있을 수 있는 자료({names})는 자료별로 허용해야 보낼 수 있습니다.",
                403,
            )
        return preview

    async def record(
        self, purpose: Purpose, item_ids: list[UUID], preview: SendPreview, model: str | None, outcome: str
    ) -> None:
        await self._repo.record(
            purpose, item_ids, preview.chunk_count, preview.char_count, model, outcome, self._clock()
        )

    async def transmissions(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self._repo.transmissions(limit)

    async def set_ai_allowed(self, item_id: UUID, allowed: bool) -> bool:
        return await self._repo.set_ai_allowed(item_id, allowed, self._clock())
