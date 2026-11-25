"""OCR HTTP 서비스 (구현설계서 D-IMP-07).

POST /ocr  (본문: PNG/JPEG/WEBP 이미지 바이트)
  ?langs=kor+eng&psm=4&enhance=0   (psm 4: 크기가 다양한 한 단 텍스트, 스크린샷에서 가장 안정적)
→ {"text", "mean_conf", "width", "height", "regions": [{"text", "bbox": [x0,y0,x1,y1], "conf"}]}
"""

from __future__ import annotations

import csv
import io
import subprocess
import tempfile
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from PIL import Image, ImageFilter, ImageOps

Image.MAX_IMAGE_PIXELS = 120_000_000
app = FastAPI(title="DropMyInfo OCR", docs_url=None, redoc_url=None)
ALLOWED_LANGS = {"kor", "eng", "kor+eng", "eng+kor"}
MAX_EDGE = 3000


@app.get("/health")
def health() -> dict[str, str]:
    out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, check=True)  # noqa: S603,S607
    return {"status": "ok", "langs": " ".join(sorted(set(out.stdout.split()) & {"kor", "eng"}))}


def prepare(raw: bytes, enhance: bool) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(raw))
        img = ImageOps.exif_transpose(img)
    except Image.DecompressionBombError as exc:
        raise HTTPException(413, "이미지가 너무 큽니다.") from exc
    except Exception as exc:
        raise HTTPException(422, "이미지를 읽을 수 없습니다.") from exc
    img = img.convert("L")
    w, h = img.size
    scale = min(1.0, MAX_EDGE / max(w, h))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    if max(img.size) < 1600:  # 스크린샷·작은 이미지는 2배로 키워 글자 인식률을 높인다
        img = img.resize((img.size[0] * 2, img.size[1] * 2), Image.Resampling.LANCZOS)
    if enhance:  # 재시도 옵션: 밝기·대비 보정
        img = ImageOps.autocontrast(img, cutoff=2)
        img = img.filter(ImageFilter.SHARPEN)
    return img


def run_tesseract(img: Image.Image, langs: str, psm: int) -> list[dict[str, str]]:
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "in.png"
        img.save(src)
        out = subprocess.run(  # noqa: S603
            ["tesseract", str(src), "stdout", "-l", langs, "--psm", str(psm), "tsv"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=280,
            check=False,
        )
    if out.returncode != 0:
        raise HTTPException(500, "OCR 실행에 실패했습니다.")
    return list(csv.DictReader(io.StringIO(out.stdout), delimiter="\t", quoting=csv.QUOTE_NONE))


def group_lines(rows: list[dict[str, str]], scale_back: float) -> tuple[list[dict[str, object]], float]:
    lines: dict[tuple[str, str, str], dict[str, object]] = {}
    confs: list[float] = []
    for r in rows:
        text = (r.get("text") or "").strip()
        try:
            conf = float(r.get("conf") or -1)
        except ValueError:
            conf = -1
        if not text or conf < 0:
            continue
        confs.append(conf)
        key = (r["block_num"], r["par_num"], r["line_num"])
        x, y, w, h = (int(r[k]) for k in ("left", "top", "width", "height"))
        box = [x, y, x + w, y + h]
        line = lines.setdefault(key, {"words": [], "bbox": box, "confs": []})
        line["words"].append(text)  # type: ignore[attr-defined]
        line["confs"].append(conf)  # type: ignore[attr-defined]
        b = line["bbox"]
        line["bbox"] = [min(b[0], box[0]), min(b[1], box[1]), max(b[2], box[2]), max(b[3], box[3])]  # type: ignore[index]
    regions = []
    for line in lines.values():
        bbox = [int(v * scale_back) for v in line["bbox"]]  # type: ignore[attr-defined]
        cs = line["confs"]
        regions.append({
            "text": " ".join(line["words"]),  # type: ignore[arg-type]
            "bbox": bbox,
            "conf": round(sum(cs) / len(cs), 1),  # type: ignore[arg-type]
        })
    mean = round(sum(confs) / len(confs), 1) if confs else 0.0
    return regions, mean


@app.post("/ocr")
async def ocr(
    request: Request,
    langs: str = Query("kor+eng"),
    psm: int = Query(4, ge=1, le=13),
    enhance: bool = Query(False),
) -> dict[str, object]:
    if langs not in ALLOWED_LANGS:
        raise HTTPException(422, "지원하지 않는 언어입니다.")
    raw = await request.body()
    if not raw:
        raise HTTPException(422, "이미지가 비어 있습니다.")
    original = Image.open(io.BytesIO(raw))
    ow, _oh = original.size
    img = prepare(raw, enhance)
    rows = run_tesseract(img, langs, psm)
    regions, mean = group_lines(rows, ow / img.size[0])
    return {
        "text": "\n".join(r["text"] for r in regions),  # type: ignore[misc]
        "mean_conf": mean,
        "width": original.size[0],
        "height": original.size[1],
        "regions": regions,
    }
