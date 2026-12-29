"""Chart -> .dtx, the text format of DTXMania. See the importer for the layout."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterator
from itertools import product
from math import gcd
from pathlib import Path

from drumgame.chart.importers.dtx import (
    BGM_CHANNEL,
    BPM_TABLE_CHANNEL,
    DRUM_CHANNELS,
    MEASURE_LENGTH_CHANNEL,
    SE_CHANNELS,
    VIDEO_CHANNELS,
)
from drumgame.chart.model import AudioRef, Chart
from drumgame.chart.timing import beat_grid, chart_tempo_map

MAX_MEASURES = 1000  # a measure number is three digits
_ID = re.compile(r"[0-9A-Z]{2}")
_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# Each lane's channel: the first the importer lists for it.
LANE_CHANNELS: dict[str, str] = {lane: ch for ch, lane in reversed(DRUM_CHANNELS.items())}


def _ids(taken: set[str]) -> Iterator[str]:
    for a, b in product(_DIGITS, repeat=2):
        if a + b != "00" and a + b not in taken:
            yield a + b


def _text(value: str) -> str:
    """One header line's worth: ` ;` would start a comment."""
    return " ".join(value.replace(";", ",").split())


def export_dtx(chart: Chart, path: str | Path) -> list[str]:
    path = Path(path)
    warnings: list[str] = []
    tempo_map = chart_tempo_map(chart)
    headers = [f"#TITLE: {_text(chart.title)}"]
    if chart.artist:
        headers.append(f"#ARTIST: {_text(chart.artist)}")
    tempos = sorted(chart.tempos, key=lambda t: t.tick)
    first_bpm = next((t.bpm for t in reversed(tempos) if t.tick == 0), 120.0)
    headers.append(f"#BPM: {first_bpm:.10g}")

    files: list[str] = []  # everything the chart refers to, to check it is there
    samples = {key: ref for key, ref in chart.samples.items() if _ID.fullmatch(key) and key != "00"}
    ids = _ids(set(samples))
    for key, sample in sorted(samples.items()):
        headers.append(f"#WAV{key}: {sample.file}")
        headers.append(f"#VOLUME{key}: {sample.volume}")
        headers.append(f"#PAN{key}: {sample.pan}")
        files.append(sample.file)

    # (tick, channel, id) for every chip.
    chips: list[tuple[int, str, str]] = []
    silent: dict[str, str] = {}  # a note with no sound still needs an id, one per lane
    for note in chart.notes:
        if note.sample in samples:
            chips.append((note.tick, LANE_CHANNELS[note.lane], note.sample))
            continue
        if note.lane not in silent:
            silent[note.lane] = next(ids)
        chips.append((note.tick, LANE_CHANNELS[note.lane], silent[note.lane]))
    changes = [t for t in tempos if t.tick > 0]
    for tempo, key in zip(changes, _ids(set()), strict=False):
        headers.append(f"#BPM{key}: {tempo.bpm:.10g}")
        chips.append((tempo.tick, BPM_TABLE_CHANNEL, key))

    def tick_of(offset_ms: float, what: str) -> int:
        if offset_ms < 0:
            warnings.append(f"{what} starts before the chart does; it is placed at the start")
        return round(tempo_map.seconds_to_tick(max(offset_ms, 0.0) / 1000))

    def sound(track: AudioRef, channel: str) -> None:
        key = next(ids)
        headers.append(f"#WAV{key}: {track.file}")
        headers.append(f"#VOLUME{key}: {track.volume}")
        chips.append((tick_of(track.offset_ms, track.file), channel, key))
        files.append(track.file)

    if chart.audio:
        sound(chart.audio, BGM_CHANNEL)
    for layer, channel in zip(chart.layers, sorted(SE_CHANNELS), strict=False):
        sound(layer, channel)
    if chart.video:
        key = next(ids)
        headers.append(f"#AVI{key}: {chart.video.file}")
        chips.append((tick_of(chart.video.offset_ms, "the video"), VIDEO_CHANNELS[0], key))
        files.append(chart.video.file)
    if chart.image:
        headers.append(f"#PREIMAGE: {chart.image}")
        files.append(chart.image)

    lines = _measures(chart, chips)

    if any(n.ghost for n in chart.notes):
        warnings.append("DTX has no ghost notes: they are written as ordinary ones")
    if chart.sections:
        warnings.append("DTX has no section names: they are left out")
    missing = sorted({f for f in files if not (path.parent / f).is_file()})
    if missing:
        warnings.append(
            f"copy these next to {path.name}, or it will not find them: {', '.join(missing)}"
        )
    text = "\n".join(["; Written by DrumFreaks", *headers, "", *lines]) + "\n"
    try:  # what DTXMania has always read; UTF-16 (with its mark) for the rest
        data = text.encode("cp932")
    except UnicodeEncodeError:
        data = text.encode("utf-16")
    path.write_bytes(data)
    return warnings


def _measures(chart: Chart, chips: list[tuple[int, str, str]]) -> list[str]:
    """The chip lines: the song cut into measures, each cut into equal slots."""
    end = max((tick for tick, _, _ in chips), default=0)
    padding = chart.resolution * 256  # so that the last measure has an end
    grid = beat_grid(chart.resolution, chart.time_signatures, end + padding)
    bars = [beat.tick for beat in grid if beat.beat == 0]
    count = bisect_right(bars, end)
    if count > MAX_MEASURES:
        raise ValueError(f"the chart is {count} measures long; DTX holds {MAX_MEASURES}")

    placed: dict[tuple[int, str], dict[int, str]] = {}
    for tick, channel, key in chips:
        measure = bisect_right(bars, tick) - 1
        placed.setdefault((measure, channel), {})[tick - bars[measure]] = key

    lines = []
    previous = 1.0
    for measure in range(count):
        ticks = bars[measure + 1] - bars[measure]
        length = ticks / (chart.resolution * 4)
        # Written after any odd measure too, for readers that do not reset it.
        if length != 1.0 or previous != 1.0:
            lines.append(f"#{measure:03d}{MEASURE_LENGTH_CHANNEL}: {length:.10g}")
        previous = length
        for channel in sorted(ch for m, ch in placed if m == measure):
            at = placed[measure, channel]
            step = gcd(ticks, *at)
            slots = "".join(at.get(i * step, "00") for i in range(ticks // step))
            lines.append(f"#{measure:03d}{channel}: {slots}")
    return lines
