"""Record what a drum kit sends while playing, and judge a recording again.

    uv run python tools/midi_session.py record tests/data/sessions/td17.json

plays the built-in Rock Beat; play it through once without pausing. The file
holds every MIDI note with its song time, the settings it was judged with and
the result. `tests/test_midi_session.py` judges each file in that folder again
and fails if any note comes out differently.
"""

from __future__ import annotations

import json
import queue
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from drumgame.chart.demo import rock_beat
from drumgame.config import Config, default_dict
from drumgame.game.clock import SongClock
from drumgame.input.keyboard_in import KeyboardInput
from drumgame.input.mapping import Debouncer
from drumgame.input.midi_in import MidiInput

FRAME_S = 1 / 120
TAIL_S = 0.5  # judged this long past the last note, so every miss is counted


def settings_of(config: Config) -> dict[str, Any]:
    """The settings that decide how a recorded note is judged."""
    return {
        "midi_map": {str(note): lane for note, lane in sorted(config.midi_map.items())},
        "midi_channel": config.midi_channel,
        "debounce_ms": round(config.debounce_s * 1000, 3),
        "perfect_ms": round(config.windows.perfect_s * 1000, 3),
        "good_ms": round(config.windows.good_s * 1000, 3),
    }


def judge(session: dict[str, Any]) -> dict[str, Any]:
    """Feed a recording through MIDI input and the play screen, a frame at a time.
    pygame must be running with a display."""
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen

    pinned = session["settings"]
    data = default_dict()
    data["judge"] = {"perfect_ms": pinned["perfect_ms"], "good_ms": pinned["good_ms"]}
    config = Config.from_dict(data)
    hits: queue.Queue = queue.Queue()
    screen = PlayScreen(
        open_display(1280, 720, False), rock_beat(), config, hits,
        KeyboardInput(hits, {}), "recording", True,
    )  # fmt: skip
    perf = 1000.0
    screen.clock = SongClock(0.0, time_fn=lambda: perf)
    screen.start()
    anchor = perf - screen.clock.now()
    events = sorted(session["events"])
    stamp = 0.0
    midi = MidiInput(
        hits,
        {int(note): lane for note, lane in pinned["midi_map"].items()},
        Debouncer(pinned["debounce_ms"] / 1000),
        pinned["midi_channel"],
        time_fn=lambda: stamp,
    )
    fed = 0
    now = screen.clock.now()
    while now < screen.last_note_time + TAIL_S:
        perf += FRAME_S
        now = screen.clock.now()
        while fed < len(events) and events[fed][0] <= now:
            t, note, velocity, channel = events[fed]
            stamp = anchor + t
            midi.handle_message(
                SimpleNamespace(type="note_on", note=note, velocity=velocity, channel=channel)
            )
            fed += 1
        screen._drain_hits(perf)
        screen.judge.update(now)
    j, s = screen.judge, screen.judge.stats
    return {
        "stats": {
            k: getattr(s, k)
            for k in ("total", "perfect", "good", "miss", "stray", "max_combo", "score")
        },
        "notes": [
            [r.value if r else None, None if d is None else round(d * 1000, 1)]
            for r, d in zip(j.results, j.deltas, strict=True)
        ],
    }


def record(path: Path) -> int:
    from drumgame import main
    from drumgame.config import load_config
    from drumgame.game.screens.play import PlayScreen

    config = load_config()
    session = main.Session(config, main.build_parser().parse_args([]))
    try:
        if session.midi is None or not session.connected:
            print(f"no drum kit: {session.status}", file=sys.stderr)
            return 1
        screen = PlayScreen(
            session.surface, rock_beat(), config, session.hits, session.keyboard,
            session.status, True, session.audio,
        )  # fmt: skip
        events: list[list[float]] = []
        interrupted = False

        def heard(note: int, velocity: int, channel: int, lane: str | None, status: str) -> None:
            if screen.clock.running:
                t = screen.clock.to_song_time(time.perf_counter())
                events.append([round(t, 5), note, velocity, channel])

        pause = screen.toggle_pause

        def toggle_pause() -> None:
            nonlocal interrupted
            interrupted = True
            pause()

        start = screen.start

        def restart() -> None:
            events.clear()
            start()

        screen.toggle_pause = toggle_pause  # type: ignore[method-assign]
        screen.start = restart  # type: ignore[method-assign]
        session.midi.listener = heard
        screen.run()
    finally:
        session.close()
    if not screen.finished or interrupted or not events:
        print("nothing saved: play the whole song, without pausing", file=sys.stderr)
        return 1

    import pygame

    recording = {"settings": settings_of(config), "events": events}
    pygame.init()
    try:
        recording["expected"] = judge(recording)
    finally:
        pygame.quit()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(recording, separators=(",", ":")) + "\n", "utf-8")
    print(f"saved {len(events)} notes to {path}: {recording['expected']['stats']}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "record":
        raise SystemExit("usage: midi_session.py record FILE.json")
    raise SystemExit(record(Path(sys.argv[2])))
