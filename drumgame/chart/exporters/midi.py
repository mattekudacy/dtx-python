"""Chart -> Standard MIDI file, drums on channel 10 with General MIDI notes."""

from __future__ import annotations

from pathlib import Path

import mido

from drumgame.chart.importers.midi import DRUM_CHANNEL
from drumgame.chart.model import Chart

# One note per lane; each reads back as the same lane.
LANE_NOTES: dict[str, int] = {
    "kick": 36, "snare": 38, "hihat": 42, "hh_pedal": 44, "tom_hi": 48,
    "tom_mid": 45, "tom_floor": 43, "crash_l": 49, "crash_r": 57, "ride": 51,
}  # fmt: skip
VELOCITY, GHOST_VELOCITY = 100, 30


def export_midi(chart: Chart, path: str | Path) -> list[str]:
    if chart.resolution > 0x7FFF:
        raise ValueError(f"{chart.resolution} ticks a beat is more than a MIDI file can hold")
    # (tick, order, message): at one tick, notes end before others begin.
    events: list[tuple[int, int, mido.Message | mido.MetaMessage]] = []
    for tempo in chart.tempos:
        events.append(
            (tempo.tick, 1, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(tempo.bpm)))
        )
    for sig in chart.time_signatures:
        meta = mido.MetaMessage(
            "time_signature", numerator=sig.numerator, denominator=sig.denominator
        )
        events.append((sig.tick, 1, meta))
    for section in chart.sections:
        events.append((section.tick, 1, mido.MetaMessage("marker", text=section.name)))
    length = max(1, chart.resolution // 8)
    hits = {(n.tick, LANE_NOTES[n.lane]): n.ghost for n in chart.notes}
    for (tick, note), ghost in hits.items():
        velocity = GHOST_VELOCITY if ghost else VELOCITY
        on = mido.Message("note_on", channel=DRUM_CHANNEL, note=note, velocity=velocity)
        off = mido.Message("note_off", channel=DRUM_CHANNEL, note=note)
        events.append((tick, 2, on))
        events.append((tick + length, 0, off))

    track = mido.MidiTrack()
    track.append(mido.MetaMessage("track_name", name=chart.title))
    previous = 0
    for tick, _order, message in sorted(events, key=lambda e: e[:2]):
        track.append(message.copy(time=tick - previous))
        previous = tick
    midi = mido.MidiFile(type=0, ticks_per_beat=chart.resolution, charset="utf-8")
    midi.tracks.append(track)
    midi.save(path)

    if chart.audio or chart.video:
        return ["a MIDI file holds only the notes: the audio and video are left out"]
    return []
