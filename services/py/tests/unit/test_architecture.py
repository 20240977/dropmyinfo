"""계층 의존 규칙(NFR-ARCH-001)을 소스 수준에서 검사한다. lint-imports와 이중 확인."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "dropmyinfo"
FRAMEWORKS = {"fastapi", "sqlalchemy", "redis", "dramatiq", "httpx", "asyncpg", "structlog", "pydantic"}


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods.add(node.module)
        elif isinstance(node, ast.Import):
            mods.update(alias.name for alias in node.names)
    return mods


@pytest.mark.parametrize("path", sorted((SRC / "domain").rglob("*.py")), ids=str)
def test_domain_uses_standard_library_only(path: Path) -> None:
    assert not (_imported_roots(path) & FRAMEWORKS)
    assert not any(
        m.startswith(("dropmyinfo.application", "dropmyinfo.adapters", "dropmyinfo.bootstrap"))
        for m in _imported_modules(path)
    )


@pytest.mark.parametrize("path", sorted((SRC / "application").rglob("*.py")), ids=str)
def test_application_does_not_depend_on_adapters(path: Path) -> None:
    assert not (_imported_roots(path) & (FRAMEWORKS - {"pydantic", "structlog"}))
    assert not any(
        m.startswith(("dropmyinfo.adapters", "dropmyinfo.bootstrap")) for m in _imported_modules(path)
    )


def test_checker_detects_violation(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("from fastapi import FastAPI\n", encoding="utf-8")
    assert "fastapi" in _imported_roots(bad) & FRAMEWORKS
