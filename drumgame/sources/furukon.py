"""Songs from the Furukon Simfiles Repository (https://dtx.furukon.com/).

The site's catalogue is a public Google Sheet, its cover art and preview clips
are on the site itself, and every song is a zip on Google Drive. This module
reads the catalogue (keeping a copy for next time), downloads one song's zip and
unpacks it into the songs folder with the ordinary zip importer.

Nothing is fetched unless the player opens the screen, and no song is downloaded
unless the player asks for that song.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from drumgame.importer import ImportFailed, ImportResult, import_zip

NAME = "Furukon Simfiles Repository"
SITE = "dtx.furukon.com"
SHEET_URL = (
    "https://docs.google.com/spreadsheets/d/1YVuBrIXrRFgKbXQ1uz95bMiQCka-sbmuVNcudELhC3A/gviz/tq?"
)
UPLOADS = f"https://{SITE}/uploads/"
DRIVE_URL = "https://drive.usercontent.google.com/download?id={}&export=download&confirm=t"
USER_AGENT = "dtx-song-downloader/1.0"  # says what this is, nothing about who runs it
TIMEOUT_S = 30
MAX_CATALOG = 8 * 1024**2
MAX_ART = 8 * 1024**2  # a banner or a preview clip
MAX_DOWNLOAD = 2 * 1024**3
CHUNK = 256 * 1024

Opener = Callable[..., Any]  # urllib.request.urlopen, or a stand-in in tests
Progress = Callable[[int, int], None]  # bytes so far, total (0 if unknown)


class SourceError(Exception):
    """Fetching went wrong; the message says how, in plain words."""


class Cancelled(SourceError):
    pass


@dataclass(frozen=True)
class Song:
    drive_id: str
    folder: str  # "599 - ROOKiEZ is PUNKD - IN MY WORLD"
    title: str
    artist: str
    comment: str
    levels: tuple[tuple[str, int | None], ...]  # (label, #DLEVEL 0 to 100), easiest first
    banner: str  # file names inside the song's folder on the site; "" if none
    preview: str

    @property
    def number(self) -> str:
        head = self.folder.split(" ", 1)[0]
        return head if head.isdigit() else ""

    def art_url(self, name: str) -> str:
        return UPLOADS + quote(f"{self.folder}/{name}") if name else ""


def default_dir() -> Path:
    """Where the catalogue copy and the record of downloads are kept."""
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "drumgame"


# -- the catalogue -----------------------------------------------------------


def _level(value: object) -> int | None:
    """The sheet writes a level as 5.8, 58 or 580; all mean 5.8. Returns 0..100."""
    if not isinstance(value, int | float) or value <= 0:
        return None
    if value > 100:
        return min(100, int(value // 10))
    return round(value * 10) if value < 10 else int(value)


def parse_catalog(text: str) -> list[Song]:
    """The songs in the sheet's reply (JSON inside a JavaScript call), newest
    first. Rows with no Google Drive link cannot be downloaded and are left out."""
    try:
        table = json.loads(text[text.index("{") : text.rindex("}") + 1])["table"]
        columns = [c.get("label", "") for c in table["cols"]]
        rows = [
            {columns[i]: (cell or {}).get("v") for i, cell in enumerate(r["c"])}
            for r in table["rows"]
        ]
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise SourceError("the song list is not in the form expected") from exc
    songs = []
    for row in rows:

        def cell(name: str, row: dict = row) -> str:
            value = row.get(name)
            return value.strip() if isinstance(value, str) else ""

        found = re.match(r"https://drive\.google\.com/file/d/([\w-]+)", cell("Link"))
        folder = cell("Directory")
        if not found or not folder:
            continue
        labels = [n for n in range(1, 6) if cell(f"L{n}Label")]

        def first(column: str, labels: list[int] = labels, cell: Callable = cell) -> str:
            return next((v for n in labels if (v := cell(f"L{n}{column}"))), "")

        levels = tuple((cell(f"L{n}Label"), _level(row.get(f"L{n}Dlevel"))) for n in labels)
        songs.append(
            Song(
                found.group(1), folder, cell("Title") or folder, first("Artist"), first("Comment"),
                levels, first("Banner"), first("Preview"),
            )
        )  # fmt: skip
    if not songs:
        raise SourceError("the song list came back empty")
    return songs[::-1]


def search(songs: list[Song], query: str) -> list[Song]:
    """The songs where every word typed is somewhere in the title, artist, note or number."""
    words = query.casefold().split()
    if not words:
        return list(songs)
    return [
        s
        for s in songs
        if all(w in f"{s.title} {s.artist} {s.comment} {s.folder}".casefold() for w in words)
    ]


SORT_MODES = ("Newest", "Title", "Artist", "Level")


def sort(songs: list[Song], mode: str) -> list[Song]:
    """`songs` (newest first, as the catalogue gives them) in the order asked
    for. Level goes by each song's hardest chart, easiest first. Songs missing
    what is sorted on go last."""
    if mode == "Newest":
        return list(songs)

    def key(s: Song):
        title = s.title.casefold()
        if mode == "Artist":
            return (not s.artist, s.artist.casefold(), title)
        if mode == "Level":
            top = max((level for _label, level in s.levels if level is not None), default=None)
            return (top is None, top or 0, title)
        return (False, title, "")

    return sorted(songs, key=key)


def _open(url: str, opener: Opener | None, **headers: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **headers})
    return (opener or urllib.request.urlopen)(request, timeout=TIMEOUT_S)


def fetch(url: str, limit: int = MAX_ART, opener: Opener | None = None) -> bytes:
    """A small file, whole."""
    try:
        with _open(url, opener) as reply:
            data = reply.read(limit + 1)
    except (OSError, ValueError) as exc:
        raise SourceError(f"could not reach the site ({exc})") from exc
    if len(data) > limit:
        raise SourceError("the file is bigger than expected")
    return data


def cached_catalog(folder: Path | None = None) -> list[Song]:
    """The copy kept from last time, or nothing."""
    path = (folder or default_dir()) / "furukon.json"
    try:
        return parse_catalog(path.read_text("utf-8"))
    except (OSError, ValueError, SourceError):
        return []


def refresh_catalog(folder: Path | None = None, opener: Opener | None = None) -> list[Song]:
    """Read the catalogue from the site and keep a copy."""
    text = fetch(SHEET_URL, MAX_CATALOG, opener).decode("utf-8", "replace")
    songs = parse_catalog(text)
    folder = folder or default_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "furukon.json").write_text(text, "utf-8")
    except OSError:
        pass  # no copy this time; the list itself is fine
    return songs


# -- one song ----------------------------------------------------------------


def size_of(song: Song, opener: Opener | None = None) -> int:
    """How big the song's zip is, in bytes (0 if the host does not say)."""
    try:
        with _open(DRIVE_URL.format(song.drive_id), opener, Range="bytes=0-0") as reply:
            total = str(reply.headers.get("Content-Range", "")).rsplit("/", 1)[-1]
    except (OSError, ValueError):
        return 0
    return int(total) if total.isdigit() else 0


def _download(song: Song, target: Path, progress: Progress, cancelled: Callable[[], bool],
              opener: Opener | None) -> None:  # fmt: skip
    """The song's zip, written to `target`."""
    try:
        with _open(DRIVE_URL.format(song.drive_id), opener) as reply, open(target, "wb") as out:
            total = int(reply.headers.get("Content-Length") or 0)
            if total > MAX_DOWNLOAD:
                raise SourceError("this song is too big to download")
            done = 0
            while chunk := reply.read(CHUNK):
                if cancelled():
                    raise Cancelled("download cancelled")
                if not done and not chunk.startswith(b"PK"):
                    # a web page instead of a zip: Drive's quota or warning page
                    raise SourceError(
                        "Google Drive would not hand over this file. It may have been "
                        f"downloaded too often today; try later, or get it from {SITE}."
                    )
                out.write(chunk)
                done += len(chunk)
                if done > MAX_DOWNLOAD:
                    raise SourceError("this song is too big to download")
                progress(done, total)
    except (OSError, ValueError) as exc:
        raise SourceError(f"the download failed ({exc})") from exc
    if not done or (total and done < total):
        raise SourceError("the download stopped part way; try again")


def _safe_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")[:120] or "song"


def install(
    song: Song,
    songs_dir: str | Path,
    progress: Progress = lambda done, total: None,
    cancelled: Callable[[], bool] = lambda: False,
    record_dir: Path | None = None,
    opener: Opener | None = None,
) -> ImportResult:
    """Download `song` and unpack it into `songs_dir`. Nothing is left behind if
    it fails or is cancelled."""
    songs_dir = Path(songs_dir)
    try:
        songs_dir.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".download-", dir=songs_dir))  # scans skip it
    except OSError as exc:
        raise SourceError(f"cannot write to {songs_dir} ({exc})") from exc
    try:
        zip_path = work / f"{_safe_name(song.folder)}.zip"
        _download(song, zip_path, progress, cancelled, opener)
        try:
            result = import_zip(zip_path, songs_dir)
        except ImportFailed as exc:
            raise SourceError(str(exc)) from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
    names = [f.name for f in result.folders] + result.skipped
    record = load_record(record_dir)
    record["songs"][song.drive_id] = names
    save_record(record, record_dir)
    return result


# -- what has been downloaded -------------------------------------------------


def load_record(folder: Path | None = None) -> dict:
    """{"agreed": bool, "songs": {drive id: [folder names]}}."""
    try:
        data = json.loads(((folder or default_dir()) / "downloads.json").read_text("utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    songs = data.get("songs")
    return {"agreed": bool(data.get("agreed")), "songs": songs if isinstance(songs, dict) else {}}


def save_record(record: dict, folder: Path | None = None) -> None:
    folder = folder or default_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "downloads.json").write_text(json.dumps(record, indent=1) + "\n", "utf-8")
    except OSError:
        pass  # forgetting what was downloaded is not worth an error


def installed(song: Song, songs_dir: str | Path, record: dict) -> bool:
    """True if the song is in the songs folder: downloaded before (and not
    deleted since), or unpacked there by hand under the site's folder name."""
    names = [*record["songs"].get(song.drive_id, []), _safe_name(song.folder)]
    return any((Path(songs_dir) / str(n)).is_dir() for n in names)
