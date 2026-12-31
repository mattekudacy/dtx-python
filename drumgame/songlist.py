"""Searching, sorting and rating songs for the song list. No pygame in here."""

from __future__ import annotations

from collections.abc import Callable

from drumgame.library import SongEntry

SORT_MODES = ("Title", "Artist", "BPM", "Best", "Favourite")
MAX_STARS = 10


def matches(song: SongEntry, query: str) -> bool:
    """Every word of `query` appears in the song's title or artist (any case)."""
    words = query.casefold().split()
    if not words:
        return True
    haystack = f"{song.title} {song.artist}".casefold()
    return all(w in haystack for w in words)


def filter_songs(songs: list[SongEntry], query: str) -> list[SongEntry]:
    return [s for s in songs if matches(s, query)]


def sort_songs(
    songs: list[SongEntry],
    mode: str,
    best_score: Callable[[SongEntry], int | None],
    is_favourite: Callable[[SongEntry], bool] = lambda s: False,
) -> list[SongEntry]:
    """`songs` in the order `mode` asks for. The built-in beat (the one with no
    folder) always stays first. Songs missing what is sorted on go last."""
    if mode not in SORT_MODES:
        raise ValueError(f"unknown sort {mode!r}")

    def key(s: SongEntry):
        title = s.title.casefold()
        if mode == "Artist":
            return (not s.artist, s.artist.casefold(), title)
        if mode == "BPM":
            return (s.bpm is None, s.bpm or 0.0, title)
        if mode == "Best":
            score = best_score(s)
            return (score is None, -(score or 0), title)
        if mode == "Favourite":
            return (not is_favourite(s), title, "")
        return (False, title, "")

    pinned = [s for s in songs if s.folder is None]
    rest = sorted((s for s in songs if s.folder is not None), key=key)
    return pinned + rest


def next_sort(mode: str) -> str:
    return SORT_MODES[(SORT_MODES.index(mode) + 1) % len(SORT_MODES)]


def stars(level: int | None) -> int | None:
    """How many of ten stars a #DLEVEL earns (it runs 0 to 100), or None with no level."""
    if level is None:
        return None
    return max(0, min(MAX_STARS, int(level / 10 + 0.5)))  # halves round up


def level_text(level: int | None) -> str:
    return "" if level is None else f"{level / 10:.1f}"
