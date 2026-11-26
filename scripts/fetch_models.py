"""임베딩 모델을 데이터 루트의 models/ 폴더로 한 번 내려받는다 (구현설계서 D-IMP-08).

- 실행 중인 embedding 컨테이너는 인터넷이 막혀 있다. 모델은 이 스크립트로 미리 받아 읽기 전용으로 마운트한다.
- 받은 커밋(revision)과 파일별 SHA-256을 models/<이름>/manifest.json에 남긴다.

사용: uv run --with huggingface_hub python scripts/fetch_models.py <데이터 루트>
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

MODELS = {
    "multilingual-e5-base": "intfloat/multilingual-e5-base",
}
# 추론에 필요한 파일만 받는다 (onnx·openvino·중복 pytorch_model.bin 제외)
ALLOW = [
    "*.json",
    "model.safetensors",
    "sentencepiece.bpe.model",
    "tokenizer*",
    "1_Pooling/*",
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(root: Path) -> None:
    from huggingface_hub import HfApi, snapshot_download

    if "onedrive" in str(root.resolve()).lower():
        raise SystemExit("OneDrive 폴더에는 모델을 저장하지 않습니다.")
    for name, repo in MODELS.items():
        dest = root / "models" / name
        manifest = dest / "manifest.json"
        if manifest.is_file():
            print(f"{name}: 이미 있음 ({json.loads(manifest.read_text('utf-8'))['revision'][:12]})")
            continue
        revision = HfApi().model_info(repo).sha
        print(f"{name}: {repo}@{revision} 내려받는 중…")
        snapshot_download(repo, revision=revision, local_dir=dest, allow_patterns=ALLOW)
        files = {
            str(p.relative_to(dest)).replace("\\", "/"): sha256(p)
            for p in sorted(dest.rglob("*"))
            if p.is_file() and ".cache" not in p.parts and p.name != "manifest.json"
        }
        manifest.write_text(
            json.dumps({"repo": repo, "revision": revision, "files": files}, ensure_ascii=False, indent=2), "utf-8"
        )
        print(f"{name}: 완료, 파일 {len(files)}개")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("사용: python scripts/fetch_models.py <데이터 루트>")
    main(Path(sys.argv[1]))
