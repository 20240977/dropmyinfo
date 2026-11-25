"""compose 구성 정책 검사 (LOC-004, LOC-005, NFR-SEC-001, NFR-SEC-002).

사용: python scripts/check_compose.py [--env-file deploy/.env]
- named volume 금지, 모든 bind mount 소스가 DMI_DATA_ROOT 아래
- 호스트 포트 공개는 web(17831)과 chatgpt-bridge(17832)만, 127.0.0.1 바인딩만
- postgres·redis·tika·ocr·embedding은 internal 네트워크에만 연결
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALLOWED_PUBLISHED = {"web": {"17831"}, "chatgpt-bridge": {"17832"}}
INTERNAL_ONLY = {"postgres", "redis", "tika", "ocr", "embedding"}


def load_config(env_file: str | None, data_root: str | None) -> dict:
    cmd = ["docker", "compose", "-f", str(ROOT / "deploy" / "compose.yaml")]
    if env_file:
        cmd += ["--env-file", env_file]
    cmd += ["config", "--format", "json"]
    env = None
    if data_root:
        import os

        env = {**os.environ, "DMI_DATA_ROOT": data_root}
    out = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf-8", env=env)  # noqa: S603
    return json.loads(out.stdout)


def norm(p: str) -> str:
    return p.replace("\\", "/").rstrip("/").lower()


def check(cfg: dict, data_root: str) -> list[str]:
    errors: list[str] = []
    root = norm(data_root)
    if cfg.get("volumes"):
        errors.append(f"named volume 금지: {sorted(cfg['volumes'])}")
    networks = cfg.get("networks", {})
    for name, svc in cfg["services"].items():
        for v in svc.get("volumes", []):
            if v.get("type") != "bind":
                errors.append(f"{name}: bind mount가 아닌 볼륨 {v}")
                continue
            src = norm(v["source"])
            if not (src == root or src.startswith(root + "/")):
                errors.append(f"{name}: 데이터 루트 밖 mount {v['source']}")
        for port in svc.get("ports", []):
            published = str(port.get("published", ""))
            if published not in ALLOWED_PUBLISHED.get(name, set()):
                errors.append(f"{name}: 허용되지 않은 포트 공개 {published}")
            if port.get("host_ip") != "127.0.0.1":
                errors.append(f"{name}: 포트 {published}가 127.0.0.1에 바인딩되지 않음")
        if name in INTERNAL_ONLY:
            for net in svc.get("networks", {}):
                if not networks.get(net, {}).get("internal"):
                    errors.append(f"{name}: internal이 아닌 네트워크 {net}에 연결됨")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file")
    ap.add_argument("--data-root", default="C:/DropMyInfoData-policy-check")
    a = ap.parse_args()
    cfg = load_config(a.env_file, None if a.env_file else a.data_root)
    data_root = a.data_root
    if a.env_file:
        for line in pathlib.Path(a.env_file).read_text(encoding="utf-8").splitlines():
            if line.startswith("DMI_DATA_ROOT="):
                data_root = line.split("=", 1)[1]
    errors = check(cfg, data_root)
    for e in errors:
        print("위반:", e)
    print("compose 정책 검사 통과" if not errors else f"위반 {len(errors)}건")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
