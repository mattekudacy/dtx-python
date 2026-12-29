"""Songs from the Furukon Simfiles Repository (https://dtx.furukon.com/).

The site's catalogue is a public Google Sheet, its cover art and preview clips
are on the site itself, and every song is a zip on Google Drive. This module
reads the catalogue (keeping a copy for next time), downloads one song's zip and
unpacks it into the songs folder with the ordinary zip importer.

Nothing is fetched unless the player opens the screen, and no song is downloaded
unless the player asks for that song.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, cast
from urllib.parse import quote

from drumgame.importer import ImportFailed, ImportResult, import_zip, is_video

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
TAIL = 128 * 1024  # enough of a zip's end to hold its list of files
MAX_PART = 600 * 1024**2  # the most held in memory, downloading without video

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


class NoRanges(SourceError):
    """The host would not send part of a file."""


class RemoteZip(io.RawIOBase):
    """A zip on the web, read a part at a time: enough of a file for `zipfile`.
    What has been fetched is kept in memory, so this is only for the parts
    other than video, which are small."""

    def __init__(self, url: str, opener: Opener | None = None) -> None:
        self.url, self.opener = url, opener
        self.size = 0
        self._at = 0
        self._parts: list[tuple[int, bytes]] = []
        self.load(None, TAIL)  # the end of a zip holds its list of files

    def load(
        self,
        start: int | None,
        length: int,
        each: Callable[[int], None] = lambda n: None,
    ) -> None:
        """Fetch `length` bytes from `start` (None: the last `length`), calling
        `each` with the size of every piece as it arrives."""
        wanted = f"-{length}" if start is None else f"{start}-{start + length - 1}"
        data = bytearray()
        try:
            with _open(self.url, self.opener, Range=f"bytes={wanted}") as reply:
                found = re.match(
                    r"bytes (\d+)-(\d+)/(\d+)", str(reply.headers.get("Content-Range", ""))
                )
                if not found:
                    raise NoRanges("Google Drive would not send part of this file")
                first, last, self.size = (int(n) for n in found.groups())
                if last - first + 1 > MAX_PART:
                    raise SourceError("this song is too big to download without its video")
                while chunk := reply.read(CHUNK):
                    data += chunk
                    each(len(chunk))
        except (OSError, ValueError) as exc:
            raise SourceError(f"the download failed ({exc})") from exc
        if len(data) != last - first + 1:
            raise SourceError("the download stopped part way; try again")
        self._parts.append((first, bytes(data)))

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._at

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._at, io.SEEK_END: self.size}[whence]
        if base + offset < 0:
            raise OSError("seek before the start")
        self._at = base + offset
        return self._at

    def read(self, n: int = -1) -> bytes:
        end = self.size if n < 0 else min(self.size, self._at + n)
        out = bytearray()
        while self._at < end:
            for first, data in self._parts:
                if first <= self._at < first + len(data):
                    piece = data[self._at - first : end - first]
                    out += piece
                    self._at += len(piece)
                    break
            else:
                self.load(self._at, min(max(end - self._at, CHUNK), self.size - self._at))
        return bytes(out)


@dataclass(frozen=True)
class Contents:
    total: int  # bytes of the whole zip; 0 if unknown
    video: int = 0  # of which video

    @property
    def lean(self) -> int:
        return self.total - self.video


def contents_of(song: Song, opener: Opener | None = None) -> Contents:
    """How big the song's zip is and how much of that is video, from the list
    of files at its end. Nothing else is downloaded."""
    try:
        remote = RemoteZip(DRIVE_URL.format(song.drive_id), opener)
        with zipfile.ZipFile(remote) as zf:
            video = sum(i.compress_size for i in zf.infolist() if is_video(i.filename))
    except (SourceError, zipfile.BadZipFile, OSError):
        return Contents(0)
    return Contents(remote.size, video)


def _install_without_video(
    song: Song, songs_dir: Path, progress: Progress, cancelled: Callable[[], bool],
    opener: Opener | None,
) -> ImportResult | None:  # fmt: skip
    """Fetch and unpack everything but the video, or None if there is none."""
    remote = RemoteZip(DRIVE_URL.format(song.drive_id), opener)
    try:
        with zipfile.ZipFile(remote) as zf:
            infos = sorted(zf.infolist(), key=lambda i: i.header_offset)
            directory = getattr(zf, "start_dir", remote.size)  # where the list begins
    except zipfile.BadZipFile as exc:
        raise SourceError("the file is not a readable zip") from exc
    if not any(is_video(i.filename) for i in infos):
        return None
    ends = [i.header_offset for i in infos[1:]] + [directory]
    spans: list[list[int]] = []  # neighbouring files are fetched in one go
    for info, end in zip(infos, ends, strict=True):
        if is_video(info.filename):
            continue
        if spans and spans[-1][1] == info.header_offset:
            spans[-1][1] = end
        else:
            spans.append([info.header_offset, end])
    total = sum(end - start for start, end in spans)
    if total > MAX_PART:
        raise SourceError("this song is too big to download without its video")
    done = 0

    def arrived(n: int) -> None:
        nonlocal done
        if cancelled():
            raise Cancelled("download cancelled")
        done += n
        progress(done, total)

    for start, end in spans:
        remote.load(start, end - start, arrived)
    name = f"{_safe_name(song.folder)}.zip"
    try:
        return import_zip(name, songs_dir, source=cast(IO[bytes], remote), skip=is_video)
    except ImportFailed as exc:
        raise SourceError(str(exc)) from exc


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


def _install_whole(
    song: Song, songs_dir: Path, progress: Progress, cancelled: Callable[[], bool],
    opener: Opener | None, video: bool,
) -> ImportResult:  # fmt: skip
    try:
        work = Path(tempfile.mkdtemp(prefix=".download-", dir=songs_dir))  # scans skip it
    except OSError as exc:
        raise SourceError(f"cannot write to {songs_dir} ({exc})") from exc
    try:
        zip_path = work / f"{_safe_name(song.folder)}.zip"
        _download(song, zip_path, progress, cancelled, opener)
        try:
            return import_zip(zip_path, songs_dir, skip=(lambda n: False) if video else is_video)
        except ImportFailed as exc:
            raise SourceError(str(exc)) from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install(
    song: Song,
    songs_dir: str | Path,
    progress: Progress = lambda done, total: None,
    cancelled: Callable[[], bool] = lambda: False,
    record_dir: Path | None = None,
    opener: Opener | None = None,
    video: bool = True,
) -> ImportResult:
    """Download `song` and unpack it into `songs_dir`, with or without its
    video. Nothing is left behind if it fails or is cancelled."""
    songs_dir = Path(songs_dir)
    try:
        songs_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SourceError(f"cannot write to {songs_dir} ({exc})") from exc
    result = None
    if not video:
        with contextlib.suppress(NoRanges):  # else take the whole file
            result = _install_without_video(song, songs_dir, progress, cancelled, opener)
    if result is None:
        result = _install_whole(song, songs_dir, progress, cancelled, opener, video)
    names = [f.name for f in result.folders] + result.skipped
    with _record_lock:  # nobody else's change may slip in between
        record = load_record(record_dir)
        record["songs"][song.drive_id] = names
        save_record(record, record_dir)
    return result


# -- what has been downloaded -------------------------------------------------


# The download thread and the screen both use the record file.
_record_lock = threading.RLock()


def load_record(folder: Path | None = None) -> dict:
    """{"agreed": bool, "songs": {drive id: [folder names]}}."""
    try:
        with _record_lock:
            text = ((folder or default_dir()) / "downloads.json").read_text("utf-8")
        data = json.loads(text)
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    songs = data.get("songs")
    return {"agreed": bool(data.get("agreed")), "songs": songs if isinstance(songs, dict) else {}}


def save_record(record: dict, folder: Path | None = None) -> None:
    folder = folder or default_dir()
    # Written beside the old file, then swapped in: a crash or a full disk
    # half way through leaves the old record as it was.
    part = folder / "downloads.json.part"
    try:
        with _record_lock:
            folder.mkdir(parents=True, exist_ok=True)
            part.write_text(json.dumps(record, indent=1) + "\n", "utf-8")
            os.replace(part, folder / "downloads.json")
    except OSError:  # forgetting what was downloaded is not worth an error
        with contextlib.suppress(OSError):
            part.unlink()


def installed(song: Song, songs_dir: str | Path, record: dict) -> bool:
    """True if the song is in the songs folder: downloaded before (and not
    deleted since), or unpacked there by hand under the site's folder name."""
    names = [*record["songs"].get(song.drive_id, []), _safe_name(song.folder)]
    return any((Path(songs_dir) / str(n)).is_dir() for n in names)
