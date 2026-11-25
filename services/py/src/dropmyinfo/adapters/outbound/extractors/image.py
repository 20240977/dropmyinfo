"""이미지 추출기: 기본 메타데이터와 썸네일, OCR 대상 표시 (FR-EXT-003)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from dropmyinfo.adapters.outbound.extractors.base import ExtractionError, Source
from dropmyinfo.domain.document import NormalizedDocument

Image.MAX_IMAGE_PIXELS = 120_000_000
IMAGE_EXT = {"JPG", "JPEG", "PNG", "WEBP", "GIF", "BMP", "TIF", "TIFF"}


class ImageExtractor:
    name = "image"
    version = "1.0.0"

    def can_handle(self, mime: str, ext: str) -> bool:
        return ext in IMAGE_EXT or (mime.startswith("image/") and mime != "image/svg+xml")

    def extract(self, src: Source) -> NormalizedDocument:
        try:
            with Image.open(src.path) as img:
                img.verify()
            with Image.open(src.path) as img:
                w, h = img.size
                fmt = img.format
        except Image.DecompressionBombError as exc:
            raise ExtractionError("EXTRACT_CORRUPTED", "이미지 해상도가 지나치게 큽니다.") from exc
        except (UnidentifiedImageError, OSError, SyntaxError) as exc:
            raise ExtractionError("EXTRACT_CORRUPTED", "이미지가 손상되어 읽을 수 없습니다.") from exc
        return NormalizedDocument(
            blocks=(),
            metadata={"image": True, "width": w, "height": h, "format": fmt},
            needs_ocr_pages=(1,),
        )


def make_thumbnail(path: Path, out: Path, edge: int = 480) -> Path:
    with Image.open(path) as opened:
        img = ImageOps.exif_transpose(opened)
        img.thumbnail((edge, edge))
        out.parent.mkdir(parents=True, exist_ok=True)
        img.convert("RGB").save(out, "PNG", optimize=True)
    return out
