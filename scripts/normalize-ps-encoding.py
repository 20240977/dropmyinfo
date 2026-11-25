"""PowerShell 5.1이 한국어를 바르게 읽도록 .ps1/.psm1을 UTF-8 BOM + CRLF로 맞춘다."""

import pathlib
import sys

root = pathlib.Path(__file__).resolve().parent
changed = 0
for p in list(root.rglob("*.ps1")) + list(root.rglob("*.psm1")):
    raw = p.read_bytes()
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\n", "\r\n")
    new = b"\xef\xbb\xbf" + text.encode("utf-8")
    if new != raw:
        p.write_bytes(new)
        changed += 1
print(f"정리한 파일: {changed}")
sys.exit(0)
