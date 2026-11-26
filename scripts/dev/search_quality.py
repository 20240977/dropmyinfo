"""검색 품질 측정: tests/fixtures/search_quality.json의 문서를 올리고 질의 50개의 Recall@5를 잰다 (Phase 22 D3).

사용: python scripts/dev/search_quality.py [--min 0.85]
- 실행 중인 DropMyInfo(127.0.0.1:17831)를 쓴다. 같은 내용 문서는 중복으로 처리되어 다시 올라가지 않는다.
- 결과: 유형별·전체 Recall@5, 놓친 질의 목록. 기준 미달이면 종료 코드 1.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile
import time
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import dmi_api  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "search_quality.json"
DONE = {"READY", "SEARCHABLE", "PARTIAL_READY", "UNSUPPORTED", "RETRYABLE_FAILED", "PERMANENT_FAILED"}


def ensure_docs(docs: list[dict[str, str]]) -> dict[str, str]:
    """문서 이름 → item_id. 처리가 끝날 때까지 기다린다."""
    ids: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for d in docs:
            p = pathlib.Path(tmp) / d["name"]
            p.write_text(d["text"], encoding="utf-8")
            ids[d["name"]] = dmi_api.upload(str(p))
    end = time.time() + 600
    pending = set(ids.values())
    while pending and time.time() < end:
        for iid in list(pending):
            if dmi_api.call("GET", f"/items/{iid}").get("processing_state") in DONE:
                pending.discard(iid)
        time.sleep(2)
    if pending:
        raise SystemExit(f"처리가 끝나지 않은 문서 {len(pending)}개")
    return ids


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=float, default=0.85)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    data = json.loads(FIXTURE.read_text("utf-8"))
    ids = ensure_docs(data["docs"])
    by_type: dict[str, list[bool]] = {}
    misses: list[str] = []
    semantic_off = False
    for qd in data["queries"]:
        r = dmi_api.call("GET", "/search?" + urllib.parse.urlencode({"q": qd["q"], "limit": 5}))
        semantic_off = semantic_off or bool(r.get("semantic_unavailable"))
        top = [i["id"] for i in r.get("items", [])][:5]
        want = {ids[n] for n in qd["expect"]}
        hit = bool(want & set(top))
        by_type.setdefault(qd["type"], []).append(hit)
        if not hit:
            titles = [i["display_title"] for i in r.get("items", [])][:5]
            misses.append(f"  - [{qd['type']}] {qd['q']} → {titles}")
    total = [h for hs in by_type.values() for h in hs]
    recall = sum(total) / len(total)
    print(f"Recall@5 전체 {recall:.3f} ({sum(total)}/{len(total)})" + (" · 의미 검색 꺼짐" if semantic_off else ""))
    for t, hs in sorted(by_type.items()):
        print(f"  {t:9s} {sum(hs)}/{len(hs)} = {sum(hs) / len(hs):.2f}")
    if misses:
        print("놓친 질의:")
        print("\n".join(misses))
    return 0 if recall >= args.min else 1


if __name__ == "__main__":
    raise SystemExit(main())
