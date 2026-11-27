"""Phase 43: 파일 이름 처리 전수 점검 — 경로 탈출·방향 제어 위장·제어 문자·예약 이름."""

from __future__ import annotations

from datetime import datetime

import pytest

from dropmyinfo.application.upload_service import safe_filename, safe_relative_path
from dropmyinfo.domain.assistant import output_folder_name
from dropmyinfo.domain.export import original_name, safe_base
from dropmyinfo.domain.filenames import strip_invisible_name, windows_safe
from dropmyinfo.domain.viewer import original_delivery

RLO = "‮"
NASTY = [
    "../../etc/passwd",
    "..\\..\\Windows\\System32\\cmd.exe",
    f"보고서{RLO}fdp.exe",
    "a​b‍.txt",
    "﻿머리.txt",
    "줄\r\n바꿈.txt",
    "널\x00문자.pdf",
    "del\x7f.txt",
    "C1\x85문자.txt",
    "왼⁦쪽⁩.txt",
    'q"uo;te.pdf',
]
INVISIBLE = [
    chr(c)
    for c in [
        *range(0, 32),
        *range(0x7F, 0xA0),
        0x061C,
        0x200B,
        0x200E,
        0x200F,
        0x202A,
        0x202E,
        0x2066,
        0x2069,
        0xFEFF,
    ]
]


def _clean(s: str) -> bool:
    return not any(ch in s for ch in INVISIBLE)


@pytest.mark.parametrize("name", NASTY)
def test_upload_display_name_has_no_path_or_invisible_chars(name: str) -> None:
    out = safe_filename(name)
    assert "/" not in out and "\\" not in out and out != ".."
    assert _clean(out)
    assert out


def test_rlo_spoof_is_neutralised() -> None:
    # 화면에 '보고서exe.pdf'처럼 보이던 이름이 실제 확장자(.exe) 그대로 드러난다
    assert safe_filename(f"보고서{RLO}fdp.exe") == "보고서fdp.exe"


def test_relative_path_drops_dotdot_and_invisible() -> None:
    assert safe_relative_path(f"a/../b/./{RLO}c/​/d.txt") == "a/b/c/d.txt"
    assert safe_relative_path("../../..") is None


@pytest.mark.parametrize("name", NASTY)
def test_content_disposition_is_single_header_line(name: str) -> None:
    d = original_delivery("PDF", name, download=True).content_disposition
    assert "\r" not in d and "\n" not in d and "\x00" not in d
    assert _clean(d)
    fallback = d.split('filename="', 1)[1].split('"', 1)[0]
    assert ";" not in fallback and "\\" not in fallback


@pytest.mark.parametrize("name", [*NASTY, "CON", "nul.txt", "COM1", "  .. "])
def test_export_and_copy_names_are_windows_safe(name: str) -> None:
    base = safe_base(name, "0123456789abcdef")
    assert _clean(base)
    assert not any(c in base for c in '<>:"/\\|?*')
    assert not base.lower().startswith(("con_", "nul_", "com1_")) or base.startswith("_")
    full = original_name(name, "0123456789abcdef", name, "PDF")
    assert _clean(full) and "/" not in full
    folder = output_folder_name(name, datetime(2026, 11, 27))
    assert _clean(folder) and not any(c in folder for c in '<>:"/\\|?*')


def test_windows_reserved_names_get_prefix() -> None:
    for n in ["CON", "con.txt", "LPT1", "aux"]:
        assert windows_safe(n, "x").startswith("_")
    assert windows_safe("console", "x") == "console"
    assert windows_safe(" . ", "대체") == "대체"


def test_strip_invisible_keeps_korean_and_normalises_nfc() -> None:
    decomposed = "한"  # 한 (NFD)
    assert strip_invisible_name(decomposed + "글.txt") == "한글.txt"
