"""의존성 조립 (구현설계서 8.2). 어댑터를 만들어 AppContext에 넣는다."""

from __future__ import annotations

from dropmyinfo.adapters.inbound.http.context import AppContext
from dropmyinfo.adapters.outbound.postgres.db import PgInstallationRepository, make_engine
from dropmyinfo.adapters.outbound.postgres.read_models import ReadModels
from dropmyinfo.application.gate_service import GateService
from dropmyinfo.bootstrap.settings import Settings


def build_context(settings: Settings) -> AppContext:
    engine = make_engine(settings.sqlalchemy_url())
    gate = GateService(settings.config_dir, settings.data_dir / "originals", PgInstallationRepository(engine))
    hosts = tuple(settings.allowed_hosts)
    return AppContext(
        gate=gate,
        allowed_hosts=hosts,
        allowed_origins=tuple(f"http://{h}" for h in hosts),
        services={"engine": engine, "settings": settings, "read_models": ReadModels(engine)},
    )
