"""DropMyInfo 호스트 에이전트 (Phase 41, FR-AST-005·008, NFR-SEC-010).

Windows PC에서 직접 도는 작은 HTTP 서버다. Docker 안에서는 알 수 없는 PC 실측값(CPU·RAM·디스크·BitLocker)과
컨테이너 상태를 api에 알려 준다.

보안 규칙
- 127.0.0.1에만 연다(다른 PC에서 접근 불가).
- 모든 요청에 페어링 토큰(start.ps1이 데이터 루트 config/agent-token에 만든 값)이 있어야 한다. 비교는 상수 시간.
- 브라우저에서 온 요청(Origin 헤더가 있음)은 모두 거부한다. 에이전트는 api 컨테이너만 부른다.
- 허용 작업은 아래 ROUTES에 고정한다. 임의 명령·파일 경로를 받는 작업은 없다.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psutil

VERSION = "0.1.0"
HOST = "127.0.0.1"
PORT = 17833
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(args: list[str], timeout: float = 5.0) -> tuple[int, str]:
    try:
        r = subprocess.run(  # noqa: S603 - 고정 인자만, 셸 없음
            args, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW, encoding="utf-8", errors="replace"
        )
        return r.returncode, r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""


def docker_status() -> list[dict[str, str]] | None:
    """DropMyInfo 컨테이너 이름·상태. docker가 없으면 None."""
    if not shutil.which("docker"):
        return None
    code, out = _run(["docker", "ps", "-a", "--filter", "name=dropmyinfo-", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"])
    if code != 0:
        return None
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            name = parts[0].removeprefix("dropmyinfo-").rsplit("-", 1)[0]
            health = "healthy" if "(healthy)" in parts[2] else "unhealthy" if "(unhealthy)" in parts[2] else ""
            rows.append({"name": name, "state": parts[1], "health": health})
    return sorted(rows, key=lambda r: r["name"])


_bitlocker_cache: dict[str, Any] = {}


def bitlocker() -> dict[str, Any]:
    """시스템 드라이브 BitLocker 보호 상태(10분 동안 기억). 확인이 몇 초 걸리므로 응답을 막지 않게 백그라운드에서 갱신하고,
    아직 모르면 'checking'을 돌려준다."""
    fresh = time.monotonic() - _bitlocker_cache.get("at", float("-inf")) < 600
    if not fresh and not _bitlocker_cache.get("running"):
        _bitlocker_cache["running"] = True
        threading.Thread(target=_refresh_bitlocker, daemon=True).start()
    if "value" in _bitlocker_cache:
        return _bitlocker_cache["value"]
    return {"drive": os.environ.get("SystemDrive", "C:"), "status": "unknown", "reason": "확인하는 중"}


def _refresh_bitlocker() -> None:
    try:
        _check_bitlocker()
    finally:
        _bitlocker_cache["running"] = False


def _check_bitlocker() -> None:
    drive = os.environ.get("SystemDrive", "C:")
    value: dict[str, Any] = {"drive": drive, "status": "unknown", "reason": "관리자 권한 필요"}
    if sys.platform == "win32":
        code, out = _run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", f"(Get-BitLockerVolume -MountPoint '{drive}').ProtectionStatus"],
            timeout=8,
        )
        text = out.strip()
        if code == 0 and text in ("On", "Off"):
            value = {"drive": drive, "status": text.lower(), "reason": ""}
    else:
        value["reason"] = "Windows가 아님"
    _bitlocker_cache.update(at=time.monotonic(), value=value)


def metrics() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        disks.append({"mount": part.mountpoint, "total": u.total, "free": u.free, "percent": round(u.percent, 1)})
    return {
        "measured_at": datetime.now(UTC).isoformat(),
        "cpu_percent": round(psutil.cpu_percent(interval=0.5), 1),
        "cpu_count": psutil.cpu_count(logical=True),
        "memory": {"total": vm.total, "available": vm.available, "percent": round(vm.percent, 1)},
        "disks": disks,
        "docker": docker_status(),
        "bitlocker": bitlocker(),
    }


ROUTES = {"/v1/health": lambda: {"status": "ok", "version": VERSION}, "/v1/metrics": metrics}  # 허용 작업 고정


class Handler(BaseHTTPRequestHandler):
    server_version = "dmi-host-agent"
    token: bytes = b""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - 요청 내용을 남기지 않는다
        return

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self) -> str | None:
        if self.headers.get("Origin") is not None:
            return "ORIGIN_NOT_ALLOWED"  # 브라우저에서 온 요청은 받지 않는다
        auth = self.headers.get("Authorization", "")
        given = auth.removeprefix("Bearer ").encode("utf-8")
        if not self.token or not auth.startswith("Bearer ") or not hmac.compare_digest(given, self.token):
            return "TOKEN_REQUIRED"
        return None

    def do_GET(self) -> None:  # noqa: N802
        denied = self._authorized()
        if denied:
            self._send(403 if denied == "ORIGIN_NOT_ALLOWED" else 401, {"code": denied})
            return
        fn = ROUTES.get(self.path.split("?", 1)[0])
        if fn is None:
            self._send(404, {"code": "NOT_ALLOWED"})
            return
        try:
            self._send(200, fn())
        except Exception as exc:  # noqa: BLE001 - 에이전트는 멈추지 않는다
            self._send(500, {"code": "AGENT_ERROR", "type": type(exc).__name__})

    def do_POST(self) -> None:  # noqa: N802 - 쓰기 작업은 없다
        self._send(405, {"code": "NOT_ALLOWED"})

    do_PUT = do_DELETE = do_PATCH = do_POST  # noqa: N815


def load_token(path: Path) -> bytes:
    value = path.read_text(encoding="utf-8").strip()
    if len(value) < 32:
        raise SystemExit("페어링 토큰이 너무 짧습니다. start.ps1로 다시 만드세요.")
    return value.encode("utf-8")


class ExclusiveServer(ThreadingHTTPServer):
    """포트를 단독으로 연다. Windows는 SO_REUSEADDR이면 다른 프로그램이 같은 포트를 함께 열어 에이전트를 사칭하고
    api가 보내는 토큰을 가로챌 수 있다. SO_EXCLUSIVEADDRUSE로 막고, 이미 누가 쓰고 있으면 시작하지 않는다."""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self) -> None:
        import socket

        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(token_file: Path, port: int = PORT) -> ThreadingHTTPServer:
    Handler.token = load_token(token_file)
    httpd = ExclusiveServer((HOST, port), Handler)
    psutil.cpu_percent(interval=None)  # 첫 측정 기준점
    bitlocker()  # 시작할 때 미리 확인을 걸어 둔다
    return httpd


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dmi-host-agent")
    ap.add_argument("--token-file", required=True, type=Path)
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args(argv)
    httpd = serve(args.token_file, args.port)
    if sys.stdout is not None:  # 창 없는 실행 파일(--noconsole)에는 표준 출력이 없다
        print(f"DropMyInfo 호스트 에이전트 {VERSION}: http://{HOST}:{args.port}", flush=True)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        while t.is_alive():
            t.join(1)
    except KeyboardInterrupt:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
