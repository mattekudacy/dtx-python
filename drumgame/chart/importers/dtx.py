""".dtx (DTXMania) -> Chart.

A .dtx file is text. Header lines look like `#TITLE: name`; chip lines look
like `#00112: 0100020000000300`: a 3-digit measure, a 2-character channel, then
the measure cut into equal slots of two characters each (`00` is empty, anything
else is a chip, usually the id of the sample it plays).

What is read: the drum channels, tempo (`#BPM`, `#BASEBPM`, channels 03 and 08),
measure length (channel 02) and the first backing track (channel 01). What is
ignored: guitar and bass channels, drum samples, volume and pan, anything
conditional.
"""

from __future__ import annotations

import contextlib
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from drumgame.chart.model import (
    AudioRef,
    Chart,
    Note,
    SampleRef,
    TempoEvent,
    TimeSigEvent,
    VideoRef,
)
from drumgame.chart.timing import chart_tempo_map

RESOLUTION = 480
DEFAULT_BPM = 120.0

# Channel -> lane. The channels match `EChannel.cs` in DTXMania's own source
# (github.com/limyz/DTXmaniaNX): HiHatClose, Snare, BassDrum, HighTom, LowTom,
# Cymbal, FloorTom, HiHatOpen, RideCymbal, LeftCymbal, LeftPedal, LeftBassDrum.
# Which lane each lands on is our choice. Hidden chips (0x31 to 0x3C, the same
# order) are deliberately not here: the game does not show those.
DRUM_CHANNELS: dict[str, str] = {
    "11": "hihat",  # hi-hat, closed
    "12": "snare",
    "13": "kick",  # bass drum
    "14": "tom_hi",
    "15": "tom_mid",  # "low tom"
    "16": "crash_r",  # "cymbal"
    "17": "tom_floor",
    "18": "hihat",  # hi-hat, open
    "19": "ride",
    "1A": "crash_l",  # "left cymbal"
    "1B": "hh_pedal",  # "left pedal"
    "1C": "kick",  # "left bass drum"
}

BGM_CHANNEL = "01"
# Sound-effect channels. Many older charts put the whole song on one of these.
SE_CHANNELS = frozenset(f"{n:02d}" for n in (*range(61, 70), *range(70, 93)))
VIDEO_CHANNELS = ("54", "5A")  # start a movie, in a window or full screen
SONG_BYTES = 500_000  # a sample this big on such a channel is the song, not an effect
MEASURE_LENGTH_CHANNEL = "02"
BPM_CHANNEL = "03"  # value is hex, added to #BASEBPM
BPM_TABLE_CHANNEL = "08"  # value names a #BPMzz header, which is added to #BASEBPM

_OBJECT = re.compile(r"#(\d{3})([0-9A-Za-z]{2})\s*:\s*(\S+)")
_HEADER = re.compile(r"#([A-Za-z_]\w*)\s*:?\s*(.*)")
_COMMENT = re.compile(r"\s+;.*$")  # `#WAV01: bgm.ogg ;BGM` carries a trailing note
_BASE36 = re.compile(r"[0-9A-Z]{2}")
_HEX = re.compile(r"[0-9A-F]{2}")


@dataclass
class DtxImport:
    chart: Chart
    warnings: list[str] = field(default_factory=list)
    ignored_chips: int = 0

    def summary(self) -> str:
        counts = Counter(n.lane for n in self.chart.notes)
        lanes = ", ".join(
            f"{lane} {n}" for lane, n in sorted(counts.items(), key=lambda kv: -kv[1])
        )
        return f"imported {len(self.chart.notes)} notes ({lanes or 'none'})"


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode(
            "utf-16"
        )  # newer tools write UTF-16; Shift-JIS would accept it as garbage
    for encoding in ("utf-8-sig", "cp932"):  # older files are Shift-JIS
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _signature(multiplier: float) -> tuple[int, int] | None:
    """A measure `multiplier` times as long as 4/4, as a time signature."""
    for denominator in (4, 8, 16, 32):
        numerator = multiplier * denominator
        if numerator >= 1 and abs(numerator - round(numerator)) < 1e-6:
            return round(numerator), denominator
    return None


def find_file(folder: Path, name: str) -> str | None:
    """`name` as it is spelled on disk. Files named on Windows often differ in
    case from the name in the chart, which matters on Linux."""
    name = name.replace("\\", "/")
    # No shortcut for an exact match: on a case-insensitive disk (macOS, Windows)
    # it would "exist" under any spelling, and the caller wants the real one.
    parts = name.split("/")
    current = folder
    found: list[str] = []
    for part in parts:
        try:
            names = [e.name for e in current.iterdir() if e.name.lower() == part.lower()]
            match = part if part in names else (names[0] if names else None)
        except OSError:
            return None
        if match is None:
            return None
        found.append(match)
        current = current / match
    return "/".join(found) if current.is_file() else None


def read_headers(path: str | Path) -> dict[str, str]:
    """Just the `#NAME: value` lines of a .dtx, upper-cased names (first wins).
    Cheap enough to run over a whole library; the notes are not read."""
    headers: dict[str, str] = {}
    for raw in read_text(Path(path)).splitlines():
        line = raw.strip()
        if not line.startswith("#") or _OBJECT.match(line):
            continue
        h = _HEADER.match(line)
        if h:
            headers.setdefault(h.group(1).upper(), _COMMENT.sub("", h.group(2)).strip())
    return headers


def import_dtx(path: str | Path) -> DtxImport:
    path = Path(path)
    warnings: list[str] = []
    headers: dict[str, str] = {}
    chips: list[tuple[int, str, str]] = []  # (measure, channel, data)

    for raw in read_text(path).splitlines():
        line = raw.strip()
        if not line.startswith("#"):
            continue  # blank, or a `;` comment
        m = _OBJECT.match(line)
        if m:
            chips.append((int(m.group(1)), m.group(2).upper(), m.group(3)))
            continue
        h = _HEADER.match(line)
        if h:
            headers.setdefault(h.group(1).upper(), _COMMENT.sub("", h.group(2)).strip())

    base_bpm = _number(headers.get("BASEBPM"), 0.0, "#BASEBPM", warnings)
    if "BPM" in headers:
        start_bpm = _number(headers["BPM"], DEFAULT_BPM, "#BPM", warnings)
    else:
        start_bpm = DEFAULT_BPM
        warnings.append(f"no #BPM in the file; assuming {DEFAULT_BPM:g}")
    if start_bpm <= 0:
        warnings.append(f"#BPM must be positive (got {start_bpm:g}); assuming {DEFAULT_BPM:g}")
        start_bpm = DEFAULT_BPM

    # Measure lengths and where each measure starts.
    last_measure = max((m for m, _, _ in chips), default=0)
    changes: dict[int, float] = {}
    for measure, channel, data in chips:
        if channel == MEASURE_LENGTH_CHANNEL:
            try:
                value = float(data)
            except ValueError:
                value = 0.0
            if value > 0:
                changes[measure] = value
            else:
                warnings.append(f"measure {measure}: bad length {data!r}; ignored")
    # A length holds until the next one, as in DTXMania (CDTX.cs resets it each
    # measure only for BMS files).
    lengths: dict[int, float] = {}
    length = 1.0
    for mi in range(last_measure + 1):
        length = changes.get(mi, length)
        lengths[mi] = length
    starts: dict[int, int] = {}
    measure_ticks: dict[int, int] = {}
    tick = 0
    for mi in range(last_measure + 1):
        starts[mi] = tick
        measure_ticks[mi] = max(1, round(RESOLUTION * 4 * lengths[mi]))
        tick += measure_ticks[mi]

    time_sigs: list[TimeSigEvent] = []
    previous: tuple[int, int] | None = None
    for mi in range(last_measure + 1):
        sig = _signature(lengths[mi])
        if sig is None:
            warnings.append(
                f"measure {mi}: length {lengths[mi]:g} is not a time signature; using 4/4"
            )
            sig = (4, 4)
        if sig != previous:
            time_sigs.append(TimeSigEvent(starts[mi], *sig))
            previous = sig

    bpm_table = {
        key[3:].upper(): _number(value, 0.0, f"#{key}", warnings)
        for key, value in headers.items()
        if key.startswith("BPM") and len(key) == 5
    }

    notes: dict[tuple[int, str], str] = {}  # (tick, lane) -> the sample's #WAV number
    tempos: dict[int, float] = {0: start_bpm}
    bgm: list[tuple[int, str]] = []
    effects: list[tuple[int, str]] = []
    movies: list[tuple[int, str]] = []
    ignored = 0
    bad_data = 0
    for measure, channel, data in chips:
        if channel == MEASURE_LENGTH_CHANNEL:
            continue
        data = data.upper()
        if len(data) % 2 or not all(
            _BASE36.fullmatch(data[i : i + 2]) for i in range(0, len(data), 2)
        ):
            bad_data += 1
            continue
        slots = [data[i : i + 2] for i in range(0, len(data), 2)]
        for i, slot in enumerate(slots):
            if slot == "00":
                continue
            at = starts[measure] + round(i / len(slots) * measure_ticks[measure])
            if channel in DRUM_CHANNELS:
                notes[at, DRUM_CHANNELS[channel]] = slot
            elif channel in VIDEO_CHANNELS:
                movies.append((at, slot))
            elif channel == BGM_CHANNEL:
                bgm.append((at, slot))
            elif channel == BPM_CHANNEL:
                if _HEX.fullmatch(slot):
                    bpm = base_bpm + int(slot, 16)
                    if bpm > 0:
                        tempos[at] = bpm
                    else:
                        warnings.append(f"measure {measure}: tempo change to {bpm:g} skipped")
                else:
                    bad_data += 1
            elif channel == BPM_TABLE_CHANNEL:
                if slot in bpm_table and base_bpm + bpm_table[slot] > 0:
                    tempos[at] = base_bpm + bpm_table[slot]
                else:
                    warnings.append(f"measure {measure}: tempo #BPM{slot} is not defined")
            else:
                ignored += 1
                if channel in SE_CHANNELS:
                    effects.append((at, slot))
    if bad_data:
        warnings.append(f"skipped {bad_data} malformed chip lines")

    chart = Chart(
        title=headers.get("TITLE") or path.stem,
        artist=headers.get("ARTIST", ""),
        resolution=RESOLUTION,
        tempos=[TempoEvent(t, b) for t, b in sorted(tempos.items())],
        time_signatures=time_sigs or [TimeSigEvent(0, 4, 4)],
        notes=[Note(t, lane, sample=slot) for (t, lane), slot in sorted(notes.items())],
    )
    if not chart.notes:
        warnings.append("no drum notes found in this file")
    chart.audio = _backing_track(path, chart, headers, bgm or _song_on_effects(
        path, headers, effects), warnings)  # fmt: skip
    chart.layers = _layers(path, chart, headers, effects)
    chart.samples = _samples(path, headers, set(notes.values()))
    chart.video = _video(path, chart, headers, movies)
    if headers.get("PREIMAGE"):  # the banner; a missing file just means no banner
        chart.image = find_file(path.parent, headers["PREIMAGE"])
    return DtxImport(chart, warnings, ignored)


def _number(text: str | None, default: float, what: str, warnings: list[str]) -> float:
    if text is None or text == "":
        return default
    try:
        return float(text.split()[0])
    except (ValueError, IndexError):
        warnings.append(f"{what}: could not read {text!r}; using {default:g}")
        return default


def _layers(
    path: Path, chart: Chart, headers: dict[str, str], effects: list[tuple[int, str]]
) -> list[AudioRef]:
    """Long tracks on the sound-effect channels, such as a separate drum track
    that plays along with the song."""
    main = chart.audio.file if chart.audio else None
    tempo_map = chart_tempo_map(chart)
    layers = []
    for tick, slot in sorted(set(effects)):
        name = headers.get(f"WAV{slot}")
        on_disk = find_file(path.parent, name) if name else None
        if not on_disk or on_disk == main:
            continue
        if (path.parent / on_disk).stat().st_size < SONG_BYTES:
            continue  # an ordinary effect, not a track
        offset_ms = tempo_map.tick_to_seconds(tick) * 1000
        layers.append(AudioRef(on_disk, round(offset_ms, 3), _volume(headers, slot)))
    return layers


def _header_number(
    headers: dict[str, str], slot: str, names: tuple[str, str], default: int, low: int
) -> int:
    for name in names:
        with contextlib.suppress(KeyError, ValueError, IndexError):
            return max(low, min(100, int(float(headers[name + slot].split()[0]))))
    return default


def _volume(headers: dict[str, str], slot: str) -> int:
    return _header_number(headers, slot, ("VOLUME", "WAVVOL"), 100, 0)


def _samples(path: Path, headers: dict[str, str], used: set[str]) -> dict[str, SampleRef]:
    """The sounds the drum notes name, with their volume and pan, where the file
    is there."""

    found = {}
    for slot in sorted(used):
        name = headers.get(f"WAV{slot}")
        on_disk = find_file(path.parent, name) if name else None
        if on_disk:
            pan = _header_number(headers, slot, ("PAN", "WAVPAN"), 0, -100)
            found[slot] = SampleRef(on_disk, _volume(headers, slot), pan)
    return found


def _video(
    path: Path, chart: Chart, headers: dict[str, str], movies: list[tuple[int, str]]
) -> VideoRef | None:
    """The first movie chip whose file is there. One that is missing is not worth
    a warning: songs can be downloaded without their video."""
    for tick, slot in sorted(movies):
        name = headers.get(f"AVI{slot}") or headers.get(f"VIDEO{slot}")
        on_disk = find_file(path.parent, name) if name else None
        if on_disk:
            offset_ms = chart_tempo_map(chart).tick_to_seconds(tick) * 1000
            return VideoRef(on_disk, round(offset_ms, 3))
    return None


def _song_on_effects(
    path: Path, headers: dict[str, str], effects: list[tuple[int, str]]
) -> list[tuple[int, str]]:
    """For a chart with no backing chip: the chips of the biggest sound-effect
    sample, if it is big enough to be the song."""
    sizes: dict[str, int] = {}
    for slot in {slot for _tick, slot in effects}:
        name = headers.get(f"WAV{slot}")
        on_disk = find_file(path.parent, name) if name else None
        if on_disk:
            sizes[slot] = (path.parent / on_disk).stat().st_size
    if not sizes or max(sizes.values()) < SONG_BYTES:
        return []
    song = max(sizes, key=lambda slot: sizes[slot])
    return [(tick, slot) for tick, slot in effects if slot == song]


def _backing_track(
    path: Path, chart: Chart, headers: dict[str, str], bgm: list[tuple[int, str]],
    warnings: list[str],
) -> AudioRef | None:  # fmt: skip
    """The first backing-track chip's sample, placed where that chip falls."""
    if not bgm:
        return None
    bgm.sort()
    first_tick, wav_id = bgm[0]
    name = headers.get(f"WAV{wav_id}")
    if not name:
        warnings.append(f"backing track #WAV{wav_id} is not defined; playing without it")
        return None
    others = {w for _, w in bgm if w != wav_id}
    if others:
        warnings.append(
            f"{len(others)} more backing sample(s) are played later in the song; "
            f"only the first ({name}) is used"
        )
    on_disk = find_file(path.parent, name)
    if on_disk is None:
        warnings.append(f"backing track {name!r} was not found next to the chart")
        on_disk = name.replace("\\", "/")  # keep the reference; the player will warn again
    offset_ms = chart_tempo_map(chart).tick_to_seconds(first_tick) * 1000
    return AudioRef(on_disk, round(offset_ms, 3))
