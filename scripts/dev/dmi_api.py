"""개발용 API 도우미 (실서비스 점검 스크립트에서 사용). 표준 라이브러리만 쓴다.

사용 예:
  python scripts/dev/dmi_api.py upload 파일경로 [--new]      → item_id 출력
  python scripts/dev/dmi_api.py wait ITEM_ID READY,PARTIAL_READY [초]
  python scripts/dev/dmi_api.py post /items/ID/password '{"password":"x"}'
  python scripts/dev/dmi_api.py sql "SELECT ..."             → docker compose postgres에서 실행
"""

from __future__ import annotations

import hashlib
import http.cookiejar
import json
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:17831/api/v1"
ORIGIN = "http://127.0.0.1:17831"
ROOT = pathlib.Path(__file__).resolve().parents[2]

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
_token: str | None = None


def call(method: str, path: str, body: object = None, raw: bytes | None = None) -> dict:
    global _token
    headers = {"Origin": ORIGIN}
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if method != "GET":
        if _token is None:
            _token = call("GET", "/session")["csrf_token"]
        headers["X-DMI-CSRF"] = _token
    if not path.startswith("/"):
        path = "/" + path  # Git Bash는 /로 시작하는 인자를 경로로 바꾸므로 슬래시 없이 넘겨도 된다
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with opener.open(req, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return {"_status": e.code, **json.loads(e.read() or b"{}")}


def upload(path: str, new: bool = False) -> str:
    data = pathlib.Path(path).read_bytes()
    up = call("POST", "/uploads", {
        "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "filename": pathlib.Path(path).name,
        "part_size": 8 * 1024 * 1024, "duplicate_policy": "new_item" if new else "add_source",
    })  # fmt: skip
    if "upload_id" not in up:
        raise SystemExit(f"업로드 생성 실패: {up}")
    part = up["part_size"]
    for n in range(up["total_parts"]):
        call("PUT", f"/uploads/{up['upload_id']}/parts/{n}", raw=data[n * part : (n + 1) * part])
    res = call("POST", f"/uploads/{up['upload_id']}/complete")
    return str(res["item_id"])


def sql(query: str) -> str:
    out = subprocess.run(  # noqa: S603
        ["docker", "compose", "-f", str(ROOT / "deploy/compose.yaml"), "--env-file", str(ROOT / "deploy/.env"),  # noqa: S607
         "exec", "-T", "postgres", "psql", "-U", "dropmyinfo", "-d", "dropmyinfo", "-tAc", query],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )  # fmt: skip
    return out.stdout.strip()


def wait(item_id: str, states: list[str], timeout: float = 120) -> str:
    end = time.time() + timeout
    st = ""
    while time.time() < end:
        st = sql(f"SELECT processing_state FROM items WHERE id = '{item_id}'")
        if st in states:
            return st
        time.sleep(1.5)
    return f"TIMEOUT({st})"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    cmd, *args = sys.argv[1:]
    if cmd == "upload":
        print(upload(args[0], "--new" in args))
    elif cmd == "wait":
        print(wait(args[0], args[1].split(","), float(args[2]) if len(args) > 2 else 120))
    elif cmd in ("post", "get"):
        print(json.dumps(call(cmd.upper(), args[0], json.loads(args[1]) if len(args) > 1 else None), ensure_ascii=False))
    elif cmd == "sql":
        print(sql(args[0]))
