"""Bring songs into the songs folder from a zip. No pygame in here.

A zip is unpacked into a temporary folder first and moved into place only when
everything went well, so a bad or half-downloaded zip never leaves a broken
song behind. Nothing already in the songs folder is overwritten.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO

MAX_UNPACKED = 4 * 1024**3  # refuse zips that claim to unpack to more than this
JUNK = ("__macosx", ".ds_store", "thumbs.db", "desktop.ini")
MAX_LISTED = 30
VIDEO_SUFFIXES = (".mp4", ".avi", ".wmv", ".mpg", ".mpeg", ".mov", ".mkv", ".flv", ".webm", ".m4v")


def is_video(name: str) -> bool:
    return name.lower().endswith(VIDEO_SUFFIXES)


class ImportFailed(Exception):
    """The zip cannot be imported; the message says why, in plain words."""


@dataclass
class ImportResult:
    zip_name: str
    folders: list[Path] = field(default_factory=list)  # the new folders
    skipped: list[str] = field(default_factory=list)  # folders that were already there
    files: int = 0

    @property
    def ok(self) -> bool:
        return bool(self.folders)

    def summary(self) -> str:
        if self.folders:
            names = ", ".join(f.name for f in self.folders[:2])
            more = f" and {len(self.folders) - 2} more" if len(self.folders) > 2 else ""
            return f"Imported {names}{more}."
        if self.skipped:
            return f"{self.skipped[0]} is already in your songs folder."
        return f"Nothing to import from {self.zip_name}."


def _is_junk(name: str) -> bool:
    return any(part.lower() in JUNK for part in PurePosixPath(name).parts)


def _members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The files worth unpacking, each checked to stay inside the target folder."""
    out = []
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if info.is_dir() or _is_junk(name):
            continue
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or (path.parts and ":" in path.parts[0]):
            raise ImportFailed(f"{info.filename!r} would write outside the songs folder")
        out.append(info)
    return out


_JAPANESE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uff66-\uff9f]")


def _open_zip(zip_path: Path | IO[bytes]) -> zipfile.ZipFile:
    """The zip, with Japanese file names read properly. Zips made on Japanese
    Windows store names in cp932 without saying so, and Python would read them
    as cp437: the files a chart asks for would then not be found."""
    zf = zipfile.ZipFile(zip_path)
    if all(i.flag_bits & 0x800 or i.filename.isascii() for i in zf.infolist()):
        return zf
    try:
        other = zipfile.ZipFile(zip_path, metadata_encoding="cp932")
    except (UnicodeDecodeError, zipfile.BadZipFile):
        return zf
    if any(_JAPANESE.search(i.filename) for i in other.infolist()):
        zf.close()
        return other
    other.close()
    return zf


def has_charts(zip_path: str | Path) -> bool:
    """True if the zip holds at least one .dtx chart."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            return any(n.lower().endswith(".dtx") for n in zf.namelist())
    except (zipfile.BadZipFile, OSError):
        return False


def import_zip(
    zip_path: str | Path,
    songs_dir: str | Path,
    source: IO[bytes] | None = None,
    skip: Callable[[str], bool] = lambda name: False,
) -> ImportResult:
    """Unpack `zip_path` into `songs_dir`. A zip with one top-level folder keeps
    that folder's name; loose files go in a folder named after the zip.

    With `source`, the zip is read from that open file and `zip_path` only names
    it. Files for which `skip` is true are left in the zip."""
    zip_path, dest = Path(zip_path), Path(songs_dir)
    result = ImportResult(zip_path.name)
    try:
        zf = _open_zip(zip_path if source is None else source)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ImportFailed(f"{zip_path.name} is not a readable zip ({exc})") from exc
    with zf:
        members = [m for m in _members(zf) if not skip(m.filename)]
        if not any(m.filename.lower().endswith(".dtx") for m in members):
            raise ImportFailed(f"{zip_path.name} has no .dtx charts in it")
        if sum(m.file_size for m in members) > MAX_UNPACKED:
            raise ImportFailed(f"{zip_path.name} is too big to unpack")
        tops = {PurePosixPath(m.filename.replace("\\", "/")).parts[0] for m in members}
        wrapped = len(tops) == 1 and all(
            len(PurePosixPath(m.filename.replace("\\", "/")).parts) > 1 for m in members
        )
        dest.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".import-", dir=dest))  # hidden: scans skip it
        try:
            for info in members:
                rel = PurePosixPath(info.filename.replace("\\", "/"))
                target = work.joinpath(*rel.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                result.files += 1
            if wrapped:
                pieces = [(work / next(iter(tops)), dest / next(iter(tops)))]
            else:
                stem = zip_path.stem or "imported"
                pieces = [(work, dest / stem)]
            for src_dir, target in pieces:
                if target.exists():
                    result.skipped.append(target.name)
                    continue
                os.replace(src_dir, target)
                result.folders.append(target)
        except OSError as exc:
            raise ImportFailed(f"could not unpack {zip_path.name}: {exc}") from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return result


def find_zips(folders: list[Path] | None = None) -> list[Path]:
    """Zip files that look like song packs, newest first: the Downloads folder
    unless `folders` says otherwise."""
    folders = folders if folders is not None else [Path.home() / "Downloads"]
    found: list[Path] = []
    for folder in folders:
        try:
            found += [p for p in folder.iterdir() if p.suffix.lower() == ".zip" and p.is_file()]
        except OSError:
            continue
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [p for p in found if has_charts(p)][:MAX_LISTED]
