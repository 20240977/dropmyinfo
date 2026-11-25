from dropmyinfo import __version__
from dropmyinfo.bootstrap.cli import main


def test_version_command(capsys) -> None:
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == __version__
