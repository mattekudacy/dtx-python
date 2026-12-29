"""The source archives a release carries for the LGPL code in the installers."""

import hashlib
import importlib.util
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("fetch_sources", ROOT / "packaging/fetch_sources.py")
assert _spec and _spec.loader
fetch_sources = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_sources)

LIST = tomllib.loads((ROOT / "packaging/sources.toml").read_text("utf-8"))


def locked() -> dict[str, str]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))
    return {p["name"]: p.get("version", "") for p in lock["package"]}


def test_the_list_was_reviewed_for_the_locked_versions():
    """After an upgrade, check what the new wheels carry and update sources.toml."""
    versions = locked()
    assert LIST["packages"] == {name: versions[name] for name in LIST["packages"]}


def test_every_lgpl_library_has_its_source():
    files = [s["file"] for s in LIST["source"]]
    for start in ("pygame_ce-", "pyguitarpro-", "fluidsynth-", "jack2-", "libsndfile-", "mpg123-"):
        assert sum(f.startswith(start) for f in files) == 1, start
    versions = locked()
    assert f"pygame_ce-{versions['pygame-ce']}.tar.gz" in files
    assert f"pyguitarpro-{versions['pyguitarpro']}.tar.gz" in files


def write_list(tmp_path, sha256):
    original = tmp_path / "lib.tar.gz"
    original.write_bytes(b"source code")
    listing = tmp_path / "sources.toml"
    listing.write_text(
        f'[[source]]\nfile = "lib.tar.gz"\nurl = "{original.as_uri()}"\nsha256 = "{sha256}"\n'
    )
    return listing


def test_a_good_download_is_kept(tmp_path):
    listing = write_list(tmp_path, hashlib.sha256(b"source code").hexdigest())
    (kept,) = fetch_sources.fetch(tmp_path / "out", listing)
    assert kept.read_bytes() == b"source code"


def test_a_wrong_checksum_stops_the_release(tmp_path):
    listing = write_list(tmp_path, "0" * 64)
    with pytest.raises(SystemExit, match="checksum"):
        fetch_sources.fetch(tmp_path / "out", listing)
    assert not (tmp_path / "out" / "lib.tar.gz").exists()
