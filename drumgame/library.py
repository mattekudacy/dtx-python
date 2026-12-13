"""The song library: what is in the songs folder, without importing any of it.

A folder is a song pack if it has a `set.def` (DTXMania's list of a song's
difficulties). Chart files that no `set.def` mentions are listed too: .dtx files
in one folder with the same title are grouped as the difficulties of one song;
Guitar Pro, MIDI and JSON charts are one song each. Only headers are read, so
scanning a big library is quick; the notes are imported when a song is played.
"""

from __future__ import annotations

import contextlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from drumgame.chart.importers.dtx import find_file, read_headers, read_text

CHART_SUFFIXES = {".dtx", ".gp3", ".gp4", ".gp5", ".mid", ".midi", ".json"}
MAX_DEPTH = 5
_LINE = re.compile(r"#([A-Za-z_]\w*)\s*:?\s*(.*)")
_COMMENT = re.compile(r"\s+;.*$")


@dataclass(frozen=True)
class ChartEntry:
    label: str
    path: Path | None  # None is the built-in demo
    level: int | None = None  # the chart's #DLEVEL (0 to 100) when it has one


@dataclass(frozen=True)
class SongEntry:
    title: str
    artist: str
    charts: tuple[ChartEntry, ...]
    folder: Path | None = None
    banner: Path | None = None
    preview: Path | None = None
    bpm: float | None = None

    @property
    def sort_key(self) -> str:
        return self.title.casefold()


@dataclass
class Library:
    songs: list[SongEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def demo_song() -> SongEntry:
    return SongEntry("Rock Beat", "built in", (ChartEntry("Demo", None),))


def parse_set_def(text: str) -> list[dict]:
    """The songs in a set.def: [{title, artist, charts: [(label, file)]}].
    A new `#TITLE` starts a new song; `#L1LABEL`/`#L1FILE` .. `#L5` are its charts."""
    songs: list[dict] = []
    for raw in text.splitlines():
        m = _LINE.match(raw.strip())
        if not m:
            continue
        key, value = m.group(1).upper(), _COMMENT.sub("", m.group(2)).strip()
        if key == "TITLE":
            songs.append({"title": value, "artist": "", "labels": {}, "files": {}})
        elif not songs:
            continue
        elif key == "ARTIST":
            songs[-1]["artist"] = value
        else:
            mm = re.fullmatch(r"L(\d)(LABEL|FILE)", key)
            if mm:
                songs[-1]["labels" if mm.group(2) == "LABEL" else "files"][int(mm.group(1))] = value
    for s in songs:
        s["charts"] = [
            (s["labels"].get(n, f"Level {n}"), s["files"][n]) for n in sorted(s["files"])
        ]
    return songs


def _sibling(folder: Path, name: str | None) -> Path | None:
    """The file `name` in `folder`, matched ignoring case, or None."""
    real = find_file(folder, name) if name else None
    return folder / real if real else None


def _dtx_meta(path: Path) -> dict:
    h = read_headers(path)
    bpm = None
    with contextlib.suppress(ValueError):
        bpm = float(h["BPM"].split()[0]) if h.get("BPM") else None
    level = None
    with contextlib.suppress(ValueError):
        level = int(float(h["DLEVEL"].split()[0])) if h.get("DLEVEL") else None
    return {
        "level": level,
        "title": h.get("TITLE", ""), "artist": h.get("ARTIST", ""),
        "banner": _sibling(path.parent, h.get("PREIMAGE")),
        "preview": _sibling(path.parent, h.get("PREVIEW")),
        "bpm": bpm,
    }  # fmt: skip


def _walk(root: Path):
    """Folders under `root`, depth-limited, skipping hidden ones, in name order."""
    base = len(root.parts)
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        if len(Path(folder).parts) - base >= MAX_DEPTH:
            dirs[:] = []
        yield Path(folder), sorted(files)


def scan(root: str | Path) -> Library:
    """Everything playable under `root`. Problems with single files become
    warnings; they never stop the scan."""
    root = Path(root)
    lib = Library()
    if not root.is_dir():
        return lib
    for folder, files in _walk(root):
        claimed: set[str] = set()
        by_name = {f.lower(): f for f in files}
        if "set.def" in by_name:
            try:
                blocks = parse_set_def(read_text(folder / by_name["set.def"]))
            except OSError as exc:
                lib.warnings.append(f"{folder / 'set.def'}: {exc}")
                blocks = []
            for block in blocks:
                charts: list[ChartEntry] = []
                meta: dict = {}
                for label, name in block["charts"]:
                    real = find_file(folder, name)
                    if real is None:
                        lib.warnings.append(f"{folder}: set.def names {name!r}, which is missing")
                        continue
                    chart_meta = _safe_meta(folder / real, lib)
                    if not charts:
                        meta = chart_meta  # the song's banner, preview and BPM come from the first
                    charts.append(ChartEntry(label, folder / real, chart_meta.get("level")))
                    claimed.add(real.lower())
                if not charts:
                    continue
                lib.songs.append(SongEntry(
                    block["title"] or meta.get("title") or folder.name,
                    block["artist"] or meta.get("artist", ""),
                    tuple(charts), folder, meta.get("banner"), meta.get("preview"), meta.get("bpm"),
                ))  # fmt: skip
        loose = [
            f
            for f in files
            if Path(f).suffix.lower() in CHART_SUFFIXES and f.lower() not in claimed
        ]
        groups: dict[str, list[tuple[str, dict]]] = {}
        for name in loose:
            path = folder / name
            if path.suffix.lower() == ".dtx":
                meta = _safe_meta(path, lib)
                groups.setdefault(meta.get("title") or path.stem, []).append((name, meta))
            else:
                lib.songs.append(
                    SongEntry(path.stem, "", (ChartEntry(path.suffix[1:].upper(), path),), folder)
                )
        for title, members in groups.items():
            group_charts = tuple(
                ChartEntry(Path(n).stem, folder / n, m.get("level")) for n, m in members
            )
            first = members[0][1]
            lib.songs.append(SongEntry(
                title, first.get("artist", ""), group_charts, folder,
                first.get("banner"), first.get("preview"), first.get("bpm"),
            ))  # fmt: skip
    lib.songs.sort(key=lambda s: s.sort_key)
    return lib


def _safe_meta(path: Path, lib: Library) -> dict:
    try:
        return _dtx_meta(path)
    except (OSError, UnicodeError) as exc:
        lib.warnings.append(f"{path}: could not read headers: {exc}")
        return {}
