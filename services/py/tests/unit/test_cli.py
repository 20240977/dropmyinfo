from dropmyinfo import __version__
from dropmyinfo.bootstrap.cli import main


def test_version_command(capsys) -> None:
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == __version__


def test_wait_for_db_retries_then_gives_up(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """DB가 늦게 뜨면 기다렸다가 붙고, 끝내 안 되면 원래 오류를 낸다 (Phase 48)."""
    import pytest
    from sqlalchemy.exc import OperationalError

    from dropmyinfo.bootstrap import server

    calls = {"n": 0}

    class FakeConn:
        def __enter__(self):  # type: ignore[no-untyped-def]
            calls["n"] += 1
            if calls["n"] < 3:
                raise OperationalError("SELECT 1", {}, Exception("not ready"))
            return self

        def __exit__(self, *a):  # type: ignore[no-untyped-def]
            return False

        def execute(self, *a):  # type: ignore[no-untyped-def]
            return None

    class FakeEngine:
        def connect(self):  # type: ignore[no-untyped-def]
            return FakeConn()

        def dispose(self) -> None:
            pass

    monkeypatch.setattr("sqlalchemy.create_engine", lambda *a, **k: FakeEngine())
    server.wait_for_db("postgresql+asyncpg://x", timeout_s=5, interval_s=0.01)
    assert calls["n"] == 3
    calls["n"] = -1000
    with pytest.raises(OperationalError):
        server.wait_for_db("postgresql+asyncpg://x", timeout_s=0.05, interval_s=0.01)
