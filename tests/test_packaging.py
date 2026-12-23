"""The package must carry every data file the game reads at run time."""

import fnmatch
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "drumgame"


def test_every_data_file_is_listed_in_package_data():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    patterns = config["tool"]["setuptools"]["package-data"]["drumgame"]
    files = [
        p.relative_to(PKG).as_posix()
        for folder in ("data", "assets")
        for p in (PKG / folder).rglob("*")
        if p.is_file() and p.suffix != ".py" and "__pycache__" not in p.parts
    ]
    assert files  # the check is looking at something
    unlisted = [f for f in files if not any(fnmatch.fnmatch(f, pat) for pat in patterns)]
    assert unlisted == [], f"not in package-data, so missing from an installed game: {unlisted}"


def test_the_files_the_installed_package_check_wants_exist_here_too():
    import importlib.util

    spec = importlib.util.spec_from_file_location("check_package", ROOT / "tools/check_package.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in module.REQUIRED:
        assert (PKG / name).is_file(), name


def test_the_command_reports_its_version(capsys):
    import pytest

    from drumgame import main

    with pytest.raises(SystemExit) as stop:
        main.build_parser().parse_args(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith("DrumFreaks ")
    assert main.version() != ""


def test_songs_go_beside_the_command_but_in_the_home_folder_for_the_installed_app(monkeypatch):
    import sys

    from drumgame import main

    assert main.build_parser().parse_args([]).songs == "songs"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    songs = Path(main.build_parser().parse_args([]).songs)
    assert songs == Path.home() / "DrumFreaks" / "songs"
