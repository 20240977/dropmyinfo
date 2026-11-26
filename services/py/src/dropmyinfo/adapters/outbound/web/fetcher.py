"""SSRF 방어 웹 수집기 (구현설계서 7.7, NFR-SEC, Phase 23).

- http/https, 포트 80·443만
- DNS 결과가 하나라도 공인 주소가 아니면 거부: 사설·루프백·링크로컬(클라우드 메타데이터 169.254.169.254 포함)·
  CGNAT(100.64/10)·멀티캐스트·예약·미지정, IPv4 매핑 IPv6도 풀어서 검사
- 리디렉션은 직접 따라가며 최대 5회, 매번 같은 검사
- 응답 10MB, 전체 20초 제한
- 연결은 검사한 IP로만 한다(DNS 재바인딩 방지): httpx 전송 계층의 이름 해석을 검사 결과로 고정
"""

from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

MAX_BYTES = 10 * 1024 * 1024
TIMEOUT_S = 20.0
MAX_REDIRECTS = 5
ALLOWED_PORTS = {80, 443}
USER_AGENT = "DropMyInfo/0.1 (+local personal archive)"

Resolver = Callable[[str, int], list[str]]


class UrlBlocked(Exception):
    """URL_BLOCKED_PRIVATE: 내부망·허용되지 않은 주소."""


class FetchFailed(Exception):
    """URL_FETCH_FAILED: 시간 초과·크기 초과·HTTP 오류 등."""


def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchFailed(f"주소를 찾을 수 없습니다: {host}") from exc
    # IPv4를 먼저 쓴다 (컨테이너 망에서 IPv6 경로가 없는 경우가 많다)
    return sorted({str(i[4][0]) for i in infos}, key=lambda ip: (":" in ip, ip))


def is_public(ip_text: str) -> bool:
    ip = ipaddress.ip_address(ip_text.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_global) and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def check_url(url: str, resolver: Resolver = system_resolver) -> tuple[str, int, list[str]]:
    """(host, port, 검사한 IP 목록). 허용되지 않으면 UrlBlocked."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UrlBlocked("http·https 주소만 수집합니다.")
    if parts.username or parts.password:
        raise UrlBlocked("계정 정보가 들어 있는 주소는 수집하지 않습니다.")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UrlBlocked("주소에 호스트가 없습니다.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise UrlBlocked("포트 번호가 올바르지 않습니다.") from exc
    if port not in ALLOWED_PORTS:
        raise UrlBlocked("80·443 포트만 허용합니다.")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise UrlBlocked("내부 주소는 수집하지 않습니다.")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
        ips = [str(literal)]
    except ValueError:
        ips = resolver(host, port)
    if not ips or not all(is_public(ip) for ip in ips):
        raise UrlBlocked("내부망 주소로 연결되는 URL은 수집하지 않습니다.")
    return host, port, ips


@dataclass(frozen=True)
class FetchResult:
    url: str  # 리디렉션을 따라간 최종 주소
    status: int
    content_type: str
    body: bytes
    fetched_at: float


class _PinnedTransport(httpx.HTTPTransport):
    """검사한 IP로만 연결한다. TLS 검증과 SNI는 원래 호스트 이름으로 한다."""

    def __init__(self, host: str, ip: str) -> None:
        super().__init__(retries=0)
        self._host = host
        self._ip = ip

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == self._host:
            request.extensions = {**request.extensions, "sni_hostname": self._host}
            request.url = request.url.copy_with(host=self._ip)
            request.headers["Host"] = self._host  # 포트는 80·443만 허용하므로 기본 포트
        return super().handle_request(request)


def fetch(
    url: str, resolver: Resolver = system_resolver, max_bytes: int = MAX_BYTES, timeout_s: float = TIMEOUT_S
) -> FetchResult:
    deadline = time.monotonic() + timeout_s
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        host, _port, ips = check_url(current, resolver)
        left = deadline - time.monotonic()
        if left <= 0:
            raise FetchFailed("시간 초과")
        transport = _PinnedTransport(host, ips[0])
        with httpx.Client(
            transport=transport, timeout=min(left, timeout_s), follow_redirects=False
        ) as client:
            try:
                with client.stream("GET", current, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        loc = r.headers.get("location")
                        if not loc:
                            raise FetchFailed("리디렉션 주소가 없습니다.")
                        current = urljoin(current, loc)
                        continue
                    if r.status_code >= 400:
                        raise FetchFailed(f"HTTP {r.status_code}")
                    declared = int(r.headers.get("content-length") or 0)
                    if declared > max_bytes:
                        raise FetchFailed("페이지가 너무 큽니다.")
                    chunks: list[bytes] = []
                    size = 0
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise FetchFailed("페이지가 너무 큽니다.")
                        if time.monotonic() > deadline:
                            raise FetchFailed("시간 초과")
                        chunks.append(chunk)
                    return FetchResult(
                        url=current,
                        status=r.status_code,
                        content_type=r.headers.get("content-type", "").split(";")[0].strip().lower(),
                        body=b"".join(chunks),
                        fetched_at=time.time(),
                    )
            except httpx.TimeoutException as exc:
                raise FetchFailed("시간 초과") from exc
            except httpx.HTTPError as exc:
                raise FetchFailed(f"연결 실패: {type(exc).__name__}") from exc
    raise FetchFailed("리디렉션이 너무 많습니다.")
