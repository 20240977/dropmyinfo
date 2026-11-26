"""XLSX·CSV 추출기: 시트·행·열·셀 범위 보존, 병합 셀 채움 (FR-EXT-005)."""

from __future__ import annotations

import csv
import io
import zipfile

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from dropmyinfo.adapters.outbound.extractors.base import EncryptedDocument, ExtractionError, Source
from dropmyinfo.adapters.outbound.extractors.text import decode_text
from dropmyinfo.domain.document import Block, NormalizedDocument

ROWS_PER_BLOCK = 50
MAX_ROWS = 200_000
OOXML_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def table_blocks(sheet: str, rows: list[list[str]], first_row: int = 1) -> list[Block]:
    """헤더를 각 블록 앞에 붙이고 50행씩 범위 블록으로 나눈다."""
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return []
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    header, body = rows[0], rows[1:] or []
    last_col = get_column_letter(width)
    blocks: list[Block] = []
    if not body:
        rng = f"A{first_row}:{last_col}{first_row}"
        return [Block("sheet_range", " | ".join(header), {"type": "sheet_range", "sheet": sheet, "range": rng},
                      {"header": header, "rows": []})]  # fmt: skip
    for start in range(0, len(body), ROWS_PER_BLOCK):
        chunk = body[start : start + ROWS_PER_BLOCK]
        r1 = first_row + 1 + start
        r2 = r1 + len(chunk) - 1
        text = "\n".join([" | ".join(header)] + [" | ".join(r) for r in chunk])
        blocks.append(
            Block(
                "sheet_range",
                text,
                {"type": "sheet_range", "sheet": sheet, "range": f"A{r1}:{last_col}{r2}"},
                {"header": header, "rows": chunk},
            )
        )
    return blocks


class XlsxExtractor:
    name = "xlsx"
    version = "1.0.0"

    def can_handle(self, mime: str, ext: str) -> bool:
        return mime == OOXML_SHEET or ext in ("XLSX", "XLSM")

    def extract(self, src: Source) -> NormalizedDocument:
        try:
            # 병합 셀 정보가 필요하므로 read_only를 쓰지 않는다. 값은 수식 결과(data_only)
            # 보관 원본 경로에는 확장자가 없다 → 경로 대신 파일 객체로 넘겨 openpyxl의 확장자 검사를 피한다
            with src.path.open("rb") as fh:
                wb = openpyxl.load_workbook(fh, data_only=True, read_only=False)
        except InvalidFileException as exc:
            raise ExtractionError("EXTRACT_CORRUPTED", "Excel 파일 형식이 올바르지 않습니다.") from exc
        except zipfile.BadZipFile as exc:
            if src.path.read_bytes()[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                raise EncryptedDocument() from exc  # 암호화된 OOXML은 OLE 컨테이너로 저장된다
            raise ExtractionError("EXTRACT_CORRUPTED", "Excel 파일이 손상되어 읽을 수 없습니다.") from exc
        blocks: list[Block] = []
        warnings: list[str] = []
        total = 0
        try:
            for ws in wb.worksheets:
                merged: dict[tuple[int, int], object] = {}
                for rng in ws.merged_cells.ranges:
                    value = ws.cell(rng.min_row, rng.min_col).value
                    for r in range(rng.min_row, rng.max_row + 1):
                        for c in range(rng.min_col, rng.max_col + 1):
                            merged[(r, c)] = value
                rows: list[list[str]] = []
                first_row: int | None = None
                for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                    total += 1
                    if total > MAX_ROWS:
                        warnings.append(f"행이 {MAX_ROWS:,}개를 넘어 일부만 처리했습니다.")
                        break
                    values = [_cell(merged.get((r_idx, c_idx), v)) for c_idx, v in enumerate(row, start=1)]
                    if any(values):
                        first_row = first_row or r_idx
                        rows.append(values)
                blocks.extend(table_blocks(ws.title, rows, first_row or 1))
        finally:
            wb.close()
        return NormalizedDocument(
            blocks=tuple(blocks),
            title_hint=None,
            metadata={"sheet_names": wb.sheetnames},
            warnings=tuple(dict.fromkeys(warnings)),
        )


class CsvExtractor:
    name = "csv"
    version = "1.0.0"

    def can_handle(self, mime: str, ext: str) -> bool:
        return ext in ("CSV", "TSV") or mime == "text/csv"

    def extract(self, src: Source) -> NormalizedDocument:
        text = decode_text(src.path.read_bytes())
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if src.ext == "TSV" else csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)][:MAX_ROWS]
        sheet = src.filename.rsplit(".", 1)[0] or "CSV"
        return NormalizedDocument(blocks=tuple(table_blocks(sheet, rows)), metadata={"rows": len(rows)})
