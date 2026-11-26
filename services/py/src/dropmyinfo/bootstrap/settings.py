"""환경 설정 (구현설계서 8.5). 비밀값은 환경 변수가 아니라 데이터 루트의 파일에서 읽는다."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DMI_", extra="ignore")

    data_dir: Path = Path("/data")
    data_root_display: str = ""  # 호스트(Windows) 기준 데이터 루트 절대 경로. 화면 표시용
    database_url: str | None = None  # 테스트용 직접 지정
    db_host: str = "postgres"
    db_port: int = 5432
    db_name: str = "dropmyinfo"
    db_user: str = "dropmyinfo"
    db_password_file: Path = Path("/data/config/db-password")
    redis_url: str = "redis://redis:6379/0"

    max_file_bytes: int = 200 * 1024 * 1024
    scan_max_files: int = 5000
    pdf_max_pages: int = 2000
    ocr_timeout_s: int = 300
    worker_concurrency: int = 2
    embed_batch: int = 32
    log_level: str = "info"
    allowed_hosts: tuple[str, ...] = ("127.0.0.1:17831", "localhost:17831")

    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        password = self.db_password_file.read_text(encoding="utf-8").strip()
        return f"postgresql+asyncpg://{quote(self.db_user)}:{quote(password)}@{self.db_host}:{self.db_port}/{self.db_name}"

    @property
    def config_dir(self) -> Path:
        return self.data_dir / "config"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
