"""추출 전 안전 검사 (NFR-SEC-006·007): 실행 파일·형식 위장, ZIP 계열의 압축 폭탄·경로 탈출."""

from __future__ import annotations

import zipfile
from pathlib import Path

MAX_UNCOMPRESSED = 1024 * 1024 * 1024  # 1GB
MAX_RATIO = 200
MAX_MEMBERS = 20_000
ZIP_EXT = {"DOCX", "XLSX", "XLSM", "PPTX", "ODT", "ODS", "ODP", "EPUB", "ZIP"}
EXEC_MAGIC = (b"MZ", b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
EXEC_EXT = {"EXE", "DLL", "COM", "SCR", "MSI", "BAT", "CMD", "PS1", "VBS", "JS", "JAR", "SH", "APP"}


class UnsafeFile(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def check_file(path: Path, ext: str) -> None:
    head = path.open("rb").read(8)
    if head.startswith(EXEC_MAGIC) and ext not in EXEC_EXT:
        # 실행 파일인데 문서 확장자로 위장한 경우
        raise UnsafeFile("실행 파일이 다른 형식으로 위장되어 있습니다.")
    if ext in ZIP_EXT and head.startswith(b"PK"):
        check_zip(path)


def check_zip(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
    except zipfile.BadZipFile:
        return  # 손상 여부는 추출기가 판단한다
    if len(infos) > MAX_MEMBERS:
        raise UnsafeFile("압축 안의 파일 수가 비정상적으로 많습니다.")
    total = 0
    for info in infos:
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/"):
            raise UnsafeFile("압축 안에 상위 경로로 벗어나는 항목이 있습니다.")
        total += info.file_size
        if (
            info.compress_size
            and info.file_size / info.compress_size > MAX_RATIO
            and info.file_size > 10 * 1024 * 1024
        ):
            raise UnsafeFile("압축 폭탄으로 의심되는 항목이 있습니다.")
    if total > MAX_UNCOMPRESSED:
        raise UnsafeFile("압축을 풀면 크기가 지나치게 커집니다.")
