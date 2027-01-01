"""Command-line entry point."""

from __future__ import annotations

import argparse
import datetime
import itertools
import queue
import sys
import time
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from drumgame import brand, features, progress, replay, updates
from drumgame.chart.model import Chart
from drumgame.config import Config, load_config
from drumgame.game import pads
from drumgame.game.ui_sounds import UiSounds
from drumgame.history import History, charts_played, lane_misses
from drumgame.input.mapping import Debouncer
from drumgame.input.midi_in import MidiInput, list_input_ports
from drumgame.song_offsets import SongOffsets

VIRTUAL_PORT_NAME = "drumgame"


def config_overrides(args) -> dict:
    """The config settings the command line asks for, on top of the files."""
    overrides: dict = {}
    if args.layout:
        overrides["video"] = {"layout": args.layout, "lane_order": []}
    if args.fullscreen:
        overrides.setdefault("video", {})["fullscreen"] = True
    if args.ui_scale is not None:
        overrides.setdefault("video", {})["ui_scale"] = args.ui_scale
    if args.no_click:
        overrides["audio"] = {"metronome": False}
    return overrides


def version() -> str:
    """The installed version, or "dev" when run from a source tree that is not installed."""
    from importlib import metadata

    try:
        return metadata.version("drumgame")
    except metadata.PackageNotFoundError:
        return "dev"


def default_songs_dir() -> str:
    """`songs` where the command is run. The installed app is started from an icon,
    so it has no such place: it uses a folder in the player's home instead."""
    if getattr(sys, "frozen", False):
        return str(Path.home() / "DrumFreaks" / "songs")
    return "songs"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="drumgame", description="A rhythm game for electronic drums over MIDI."
    )
    p.add_argument(
        "chart",
        nargs="?",
        help="chart .json, .dtx, .gp3/.gp4/.gp5 or MIDI file (.mid); "
        "without one, the song menu opens",
    )
    p.add_argument("--version", action="version", version=f"{brand.TITLE} {version()}")
    p.add_argument("--config", help="config TOML file (default: ~/.config/drumgame/config.toml)")
    p.add_argument("--port", help="substring of the MIDI input port name to open")
    p.add_argument(
        "--virtual-port",
        action="store_true",
        help=f"create a virtual MIDI input port named {VIRTUAL_PORT_NAME!r} instead",
    )
    p.add_argument("--no-midi", action="store_true", help="keyboard only")
    p.add_argument("--layout", choices=["full", "compact"], help="lane layout")
    p.add_argument("--fullscreen", action="store_true", help="start fullscreen (F11 toggles)")
    p.add_argument(
        "--ui-scale", type=float, metavar="N", help="UI size multiplier, 0.5 to 2.0 (default 1.0)"
    )
    p.add_argument(
        "--track", type=int, metavar="N",
        help="for Guitar Pro files: the track number to play (default: the first drum track)",
    )  # fmt: skip
    p.add_argument(
        "--songs", default=default_songs_dir(), metavar="DIR",
        help="the folder the menu looks for songs in (default: %(default)s)",
    )  # fmt: skip
    p.add_argument(
        "--import", dest="import_zips", action="append", default=[], metavar="ZIP",
        help="unpack a zip of songs into the songs folder before starting (repeatable)",
    )  # fmt: skip
    p.add_argument("--no-click", action="store_true", help="turn the metronome off")
    p.add_argument(
        "--speed", type=float, default=1.0, metavar="N",
        help="practice at this fraction of full speed, 0.5 to 1 (also [ and ] while playing)",
    )  # fmt: skip
    p.add_argument(
        "--calibrate",
        action="store_true",
        help="measure latency against a click (and optionally the screen) and offer to save it",
    )
    p.add_argument(
        "--record",
        action="store_true",
        help="record a chart by playing, saved in the songs folder",
    )
    p.add_argument("--backing", metavar="FILE", help="with --record: audio to play along to")
    p.add_argument(
        "--bpm", type=float, metavar="N",
        help="with --record: the tempo (default: heard in the backing track, else 100)",
    )  # fmt: skip
    p.add_argument(
        "--first-beat", type=float, metavar="SECONDS",
        help="with --record --backing: where the first bar starts in the audio",
    )  # fmt: skip
    p.add_argument(
        "--detect-tempo", metavar="FILE", help="print the tempo and first bar of an audio file"
    )
    p.add_argument("--edit", action="store_true", help="open the chart given in the chart editor")
    p.add_argument("--list-ports", action="store_true", help="list MIDI input ports and exit")
    p.add_argument(
        "--monitor", action="store_true", help="print incoming MIDI hits (no game window)"
    )
    p.add_argument(
        "--learn",
        action="store_true",
        help="learn mode: hit each pad so the game records which MIDI notes it sends",
    )
    p.add_argument(
        "--reset-saved",
        action="store_true",
        help="forget the learned note map and calibration, then exit",
    )
    p.add_argument(
        "--save-chart", metavar="OUT.json", help="write the loaded chart as JSON and exit"
    )
    p.add_argument(
        "--export",
        metavar="OUT",
        help="write the loaded chart as .mid, .dtx or .json (by the name) and exit",
    )
    return p


TRAINER_START_SPEED = 0.6


@dataclass
class LastRun:
    """A finished run that left weak spots behind, for Training > Weak spots."""

    chart: Chart
    path: str | None
    weak: list[tuple[int, int]]


def load_chart(path: str | None, track: int | None = None) -> Chart:
    if path is None:
        from drumgame.chart.demo import rock_beat

        return rock_beat()
    if Path(path).suffix.lower() in (".mid", ".midi"):
        from drumgame.chart.importers.midi import import_midi

        result = import_midi(path)
        for warning in result.warnings:
            print(f"warning: {warning}", file=sys.stderr)
        return result.chart
    if Path(path).suffix.lower() in (".gp3", ".gp4", ".gp5", ".gp", ".gpx"):
        from drumgame.chart.importers.guitarpro import import_guitarpro

        gp = import_guitarpro(path, track)
        for warning in gp.warnings:
            print(f"warning: {warning}", file=sys.stderr)
        print(gp.summary(), file=sys.stderr)
        return gp.chart
    if Path(path).suffix.lower() == ".dtx":
        from drumgame.chart.importers.dtx import import_dtx

        dtx = import_dtx(path)
        for warning in dtx.warnings:
            print(f"warning: {warning}", file=sys.stderr)
        print(dtx.summary(), file=sys.stderr)
        return dtx.chart
    return Chart.load(path)


def export(chart: Chart, source: str | None, out: str) -> int:
    """`--export`: write the chart in another format, never over the one read."""
    from drumgame.chart.exporters import export_chart

    if source and Path(out).exists() and Path(out).samefile(source):
        print(f"not writing over the chart being read: {out}", file=sys.stderr)
        return 2
    try:
        warnings = export_chart(chart, out)
    except (OSError, ValueError) as exc:
        print(f"could not export: {exc}", file=sys.stderr)
        return 2
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"wrote {out} ({len(chart.notes)} notes)")
    return 0


def open_audio(config: Config):
    """The audio engine, or None (with a warning) if there is no usable output."""
    from drumgame.game.audio import AudioEngine

    engine = AudioEngine(config.sample_rate, config.audio_buffer)
    if engine.open():
        return engine
    print(f"audio unavailable ({engine.error}); running silent", file=sys.stderr)
    return None


def load_backing_track(chart: Chart, chart_path: str | None, rate: int):
    """Decode the chart's backing song, or None. A song that cannot be found or
    decoded is a warning, not an error: the chart is still playable."""
    if chart.audio is None:
        return None
    if chart_path is None:
        return None
    from drumgame.game.audio import load_music, mix_layers

    folder = Path(chart_path).resolve().parent
    path = folder / chart.audio.file
    if not path.is_file():
        print(
            f"warning: backing track {str(path)!r} not found; playing without it", file=sys.stderr
        )
        return None
    print(f"loading {path.name} ...", flush=True)
    try:
        music = load_music(path, rate)
    except Exception as exc:  # miniaudio raises its own error types
        print(f"warning: could not decode {path.name}: {exc}; playing without it", file=sys.stderr)
        return None
    layers = []
    for layer in chart.layers:
        try:
            pcm = load_music(folder / layer.file, rate)
        except Exception as exc:
            print(f"warning: could not decode {layer.file}: {exc}", file=sys.stderr)
            continue
        at = (layer.offset_ms - chart.audio.offset_ms) / 1000
        layers.append((pcm, at, layer.volume / 100))
    return mix_layers(music, layers, rate)


def load_chart_kit(chart: Chart, chart_path: str | None, config: Config) -> dict | None:
    """The drum sounds that came with the chart, if they are wanted."""
    if not chart.samples or chart_path is None:
        return None
    if config.drum_kit != "song" or config.hit_sounds == "off":
        return None
    from drumgame.game.kit import load_kit

    return load_kit(chart, Path(chart_path).resolve().parent, config.sample_rate)


def find_chart_image(chart: Chart, chart_path: str | None) -> Path | None:
    """The banner file next to the chart, if the chart names one that exists."""
    if not chart.image or chart_path is None:
        return None
    path = Path(chart_path).resolve().parent / chart.image
    return path if path.is_file() else None


def find_chart_video(chart: Chart, chart_path: str | None) -> Path | None:
    """The video file next to the chart, if the chart starts one that exists."""
    if chart.video is None or chart_path is None:
        return None
    path = Path(chart_path).resolve().parent / chart.video.file
    return path if path.is_file() else None


def open_midi(config: Config, args, hits, listener=None) -> MidiInput:
    midi = MidiInput(
        hits, config.midi_map, Debouncer(config.debounce_s), config.midi_channel, listener
    )
    midi.open(
        args.port if args.port is not None else config.midi_port,
        VIRTUAL_PORT_NAME if args.virtual_port else None,
    )
    return midi


def monitor(config: Config, args) -> int:
    hits: queue.Queue = queue.Queue()
    start = time.perf_counter()

    def listener(note, velocity, channel, lane, status):
        print(
            f"{time.perf_counter() - start:9.3f}s  ch {channel + 1:2}  note {note:3}  "
            f"vel {velocity:3}  {lane or '-':10} {status}",
            flush=True,
        )

    midi = open_midi(config, args, hits, listener)
    if midi.port_name is None:
        print(f"could not open a MIDI input: {midi.error}", file=sys.stderr)
        return 1
    print(f"listening on {midi.port_name!r}; hit pads, Ctrl-C to stop")
    try:
        while True:
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        midi.close()
    return 0


def init_pygame() -> None:
    """Only what the game uses. pygame.init() would also open pygame's own audio
    device, which the game does not use and which can fight over the real one."""
    import pygame

    pygame.display.init()
    pygame.font.init()


class Session:
    """The window, MIDI, audio and keyboard: opened once and shared by every
    screen, so going from the menu to a song and back does not reopen anything."""

    def __init__(self, config: Config, args, caption: str = brand.TITLE) -> None:
        import pygame

        from drumgame.game import chrome, menu_music, voices
        from drumgame.game.display import open_display
        from drumgame.input.keyboard_in import KeyboardInput, keymap_from_names

        init_pygame()
        self.config = config
        self.args = args
        self.hits: queue.Queue = queue.Queue()
        pads.PADS.queue = self.hits  # the menus listen to the kit through this
        self.midi: MidiInput | None = None
        self.audio = open_audio(config)
        self.sounds = UiSounds(self.audio, lambda: self.config.menu_volume)
        if self.audio is not None:
            menu_music.MUSIC.attach(
                self.audio, lambda: self.config.music_volume, voice=voices.voice_path(voices.NAME)
            )
        self.screen = open_display(config.width, config.height, config.fullscreen)
        chrome.set_hints(config.hints)
        pygame.display.set_caption(caption)
        self.status = ""
        self.quit_requested = False  # a screen saw the window being closed
        self.last_run: LastRun | None = None  # the latest run with weak spots to practise
        self._open_midi()
        self.keyboard = KeyboardInput(self.hits, keymap_from_names(config.keyboard))

    def _open_midi(self) -> None:
        if self.args.no_midi:
            self.status = "Keyboard only (MIDI off)"
            return
        self.midi = open_midi(self.config, self.args, self.hits)
        if self.midi.port_name is not None:
            self.status = f"MIDI: {self.midi.port_name}"
        else:
            self.status = "Keyboard only: no MIDI device found"
            print(f"MIDI unavailable ({self.midi.error}); using the keyboard", file=sys.stderr)

    def release_midi(self) -> None:
        """Let go of the MIDI port, so another screen can open it (some systems
        allow only one reader). `reopen_midi` takes it back."""
        if self.midi is not None:
            self.midi.close()
            self.midi = None

    def reopen_midi(self) -> None:
        self.release_midi()
        self._open_midi()

    def reload_config(self) -> None:
        """Read the config and saved settings again, e.g. after calibrating. A
        config that no longer loads is reported and the old one kept."""
        try:
            self.config = load_config(self.args.config, config_overrides(self.args))
        except (OSError, ValueError, KeyError) as exc:
            print(f"bad config: {exc}", file=sys.stderr)
            return
        from drumgame.input.keyboard_in import keymap_from_names

        self.keyboard.keymap = keymap_from_names(self.config.keyboard)

    @property
    def connected(self) -> bool:
        return self.midi is not None and self.midi.port_name is not None

    @property
    def surface(self):
        """The window's surface now (a screen may have toggled fullscreen)."""
        from drumgame.game.display import current_surface

        return current_surface()

    def caption(self, text: str) -> None:
        import pygame

        pygame.display.set_caption(text)

    def play_chart(
        self,
        chart: Chart,
        chart_path: str | None,
        scores=None,
        practice: bool = False,
        trainer: bool = False,
        weak: list[tuple[int, int]] | None = None,
        wait: bool = False,
        watch: bool = False,
    ):
        """Play `chart` to the end or until the player quits. Returns the screen
        (for what happened) and the stats. Records a best score if `scores` is given.
        With `practice` it opens paused, on the screen that lists the practice keys."""
        from drumgame.game.judge import grade
        from drumgame.game.screens.play import PlayScreen
        from drumgame.scores import Best

        music = (
            load_backing_track(chart, chart_path, self.config.sample_rate) if self.audio else None
        )
        banner = find_chart_image(chart, chart_path)
        self.caption(f"{brand.TITLE} - {chart.title}")
        speed = self.args.speed
        if trainer and speed >= 1.0:
            speed = TRAINER_START_SPEED  # the trainer starts slow and climbs
        path = Path(chart_path) if chart_path else None
        # Only songs that keep records keep replays (not warm-ups or the timing test).
        matching = replay_fingerprint(chart, self.config)
        stored = replay.load(path, matching) if scores is not None else None
        offsets = SongOffsets()
        screen = PlayScreen(
            self.surface, chart, self.config, self.hits, self.keyboard, self.status,
            self.connected, self.audio, music, banner, speed, practice, trainer,
            find_chart_video(chart, chart_path),
            load_chart_kit(chart, chart_path, self.config) if self.audio else None,
            wait, stored, watch,
            None if scores is None else History(path, matching),
            offsets.get(path) if path else 0,
            partial(offsets.set, path) if path else None,
            progress.log_played if scores is None else None,
            scores is not None,
        )  # fmt: skip
        if weak:
            screen.set_weak_spots(weak)
        stats = screen.run()
        if screen.offset_saved:
            self.reload_config()
        # A drill's weak spots are for W while it is up. Kept, they would be taken for
        # the built-in song's, and played into its history.
        if screen.weak_spots and (chart_path is not None or scores is not None):
            self.last_run = LastRun(chart, chart_path, screen.weak_spots)
        print(
            f"score {stats.score}  perfect {stats.perfect}  good {stats.good}  "
            f"miss {stats.miss}  stray {stats.stray}  max combo {stats.max_combo}"
        )
        counts = screen.finished and not screen.used_practice
        if scores is not None and counts and stats.total > 0:
            best = Best(stats.score, stats.accuracy, grade(stats.accuracy), stats.max_combo)
            if scores.record(path, best):
                print(f"new best: {best.grade}, {best.accuracy * 100:.1f}%")
            replay.keep(path, replay.Replay(stats.score, matching, tuple(screen.recorded)))
        return screen, stats

    def close(self) -> None:
        import pygame

        if self.audio is not None:
            self.audio.close()
        if self.midi is not None:
            self.midi.close()
        pygame.quit()


def replay_fingerprint(chart: Chart, config: Config) -> str:
    """The notes as they are played with these settings, and how they are judged."""
    from drumgame.chart.simplify import collapse_lanes
    from drumgame.chart.timing import chart_tempo_map, resolve_notes

    notes = resolve_notes(collapse_lanes(chart.notes, config.layout), chart_tempo_map(chart))
    return replay.fingerprint(notes, config.windows)


def save_calibration(offset_ms: int, visual_offset_ms: int | None) -> Path:
    """Save what was measured; a screen pass that was skipped changes nothing."""
    from drumgame import saved

    path = saved.save_section("audio", {"offset_ms": offset_ms})
    if visual_offset_ms is not None:
        saved.save_section("video", {"visual_offset_ms": visual_offset_ms})
    return path


def calibrate(config: Config, args) -> int:
    from drumgame.game.screens.calibrate import CalibrateScreen

    session = Session(config, args, f"{brand.TITLE} - calibration")
    try:
        screen = CalibrateScreen(
            session.surface, config, session.hits, session.keyboard, session.status,
            session.connected, session.audio,
        )  # fmt: skip
        result, accepted = screen.run()
    finally:
        session.close()

    if result is None:
        print("calibration did not finish; nothing saved")
        return 1
    print(
        f"median {result.median_ms:+.1f} ms (positive = late), spread {result.spread_ms:.1f} ms, "
        f"{result.used} hits; suggested audio.offset_ms = {result.offset_ms}"
    )
    if not accepted:
        print("not saved")
        return 0 if result.reliable else 1
    try:
        path = save_calibration(result.offset_ms, screen.visual_offset_ms)
    except OSError as exc:
        print(f"could not save: {exc}", file=sys.stderr)
        print(f"set it by hand: [audio] offset_ms = {result.offset_ms}", file=sys.stderr)
        return 1
    print(f"saved offset_ms = {result.offset_ms} to {path}")
    if screen.visual_offset_ms is not None:
        print(f"saved visual_offset_ms = {screen.visual_offset_ms}")
    return 0


def play(config: Config, args, chart: Chart, chart_path: str | None = None) -> int:
    from drumgame.scores import Scores

    session = Session(config, args)
    try:
        session.play_chart(chart, chart_path, Scores())
    finally:
        session.close()
    return 0


def detect_tempo(path: Path, rate: int):
    """The tempo heard in an audio file. Raises for one that cannot be read or
    has no beat to hear."""
    from drumgame.game.audio import load_music
    from drumgame.tempo import detect

    return detect(load_music(path, rate), rate)


def report_tempo(config: Config, path: str) -> int:
    """`--detect-tempo`."""
    try:
        found = detect_tempo(Path(path), config.sample_rate)
    except Exception as exc:  # miniaudio raises its own error types
        print(f"could not find a tempo in {path}: {exc}", file=sys.stderr)
        return 2
    print(f"tempo      {found.bpm:g} BPM (could be {found.bpm / 2:g} or {found.bpm * 2:g})")
    print(f"first bar  {found.first_beat_s:.3f} s into the audio")
    print(f"how much repeats at this tempo: {found.confidence:.0%}")
    return 0


def run_record(
    session: Session,
    root: Path,
    backing: Path | None = None,
    bpm: float | None = None,
    first_beat: float | None = None,
) -> Path | None:
    """The recording screen. Returns the chart that was saved, if one was."""
    from drumgame.game.screens.record import RecordScreen

    music = None
    if backing is not None and session.audio is not None:
        from drumgame.game.audio import load_music

        print(f"loading {backing.name} ...", flush=True)
        music = load_music(backing, session.config.sample_rate)
    if backing is not None and bpm is None:
        print("listening for the tempo ...", flush=True)
        try:
            found = detect_tempo(backing, session.config.sample_rate)
        except ValueError as exc:
            print(f"could not hear a tempo: {exc}", file=sys.stderr)
        else:
            bpm = found.bpm
            first_beat = found.first_beat_s if first_beat is None else first_beat
            print(f"{found.bpm:g} BPM, first bar at {found.first_beat_s:.3f} s")
    session.caption(f"{brand.TITLE} - record")
    screen = RecordScreen(
        session.surface, session.config, session.hits, session.keyboard, session.status,
        session.connected, root, session.audio, backing, music, bpm or 100, first_beat,
    )  # fmt: skip
    screen.sounds = session.sounds
    saved_to = screen.run()
    if screen.quit_requested:
        session.quit_requested = True
    return saved_to


def record(config: Config, args) -> int:
    """`--record`: record one chart, then leave."""
    backing = Path(args.backing) if args.backing else None
    if backing is not None and not backing.is_file():
        print(f"no such audio file: {backing}", file=sys.stderr)
        return 2
    session = Session(config, args, f"{brand.TITLE} - record")
    try:
        saved_to = run_record(session, Path(args.songs), backing, args.bpm, args.first_beat)
    except Exception as exc:  # miniaudio raises its own error types for a bad file
        print(f"could not record: {exc}", file=sys.stderr)
        return 2
    finally:
        session.close()
    print(f"saved {saved_to}" if saved_to else "nothing saved")
    return 0


def run_editor(session: Session, chart: Chart, chart_path: str | None, root: Path) -> Path | None:
    """The chart editor. Returns the copy that was saved, if one was."""
    from drumgame.editor import Editor
    from drumgame.game.screens.edit import EditScreen

    music, samples = None, {}
    if session.audio is not None:
        music = load_backing_track(chart, chart_path, session.config.sample_rate)
        if chart.samples and chart_path is not None and session.config.drum_kit == "song":
            from drumgame.game.kit import load_kit

            folder = Path(chart_path).resolve().parent
            samples = load_kit(chart, folder, session.config.sample_rate)
    session.caption(f"{brand.TITLE} - edit {chart.title}")
    screen = EditScreen(
        session.surface, session.config, Editor(chart), Path(chart_path) if chart_path else None,
        root, session.audio, music, samples,
    )  # fmt: skip
    screen.sounds = session.sounds
    saved_to = screen.run()
    if screen.quit_requested:
        session.quit_requested = True
    return saved_to


def edit(config: Config, args) -> int:
    """`CHART --edit`: edit one chart, then leave."""
    try:
        chart = load_chart(args.chart, args.track)
    except (OSError, ValueError, KeyError) as exc:
        print(f"could not load {args.chart}: {exc}", file=sys.stderr)
        return 2
    session = Session(config, args, f"{brand.TITLE} - edit")
    try:
        saved_to = run_editor(session, chart, args.chart, Path(args.songs))
    finally:
        session.close()
    print(f"saved {saved_to}" if saved_to else "nothing saved")
    return 0


def status_of(session: Session):
    """What the menu's status strip shows right now."""
    from drumgame import saved
    from drumgame.game.screens.hub import Status

    data = saved.load_saved().get("audio")
    offset_ms = session.config.audio_offset_s * 1000
    calibrated = (isinstance(data, dict) and "offset_ms" in data) or abs(offset_ms) > 0.01
    return Status(session.status, session.connected, offset_ms, calibrated)


def run_calibration(session: Session) -> str:
    """Calibrate inside the menu session. Returns a line to show afterwards."""
    from drumgame.game.screens.calibrate import CalibrateScreen

    session.caption(f"{brand.TITLE} - calibration")
    screen = CalibrateScreen(
        session.surface, session.config, session.hits, session.keyboard, session.status,
        session.connected, session.audio,
    )  # fmt: skip
    result, accepted = screen.run()
    if result is None:
        return "Calibration did not finish. Nothing was saved."
    if not accepted:
        return "Calibration not saved."
    try:
        save_calibration(result.offset_ms, screen.visual_offset_ms)
    except OSError as exc:
        return f"Could not save the calibration: {exc}"
    session.reload_config()
    message = f"Saved: timing offset {result.offset_ms:+d} ms."
    if screen.visual_offset_ms is not None:
        message += f" Visual offset {screen.visual_offset_ms:+d} ms."
    return message


def run_learn(session: Session) -> str:
    """Learn the pads inside the menu session. Returns a line to show afterwards."""
    from drumgame import saved
    from drumgame.game.screens.learn import LearnScreen

    if session.args.no_midi:
        return "MIDI is turned off (--no-midi), so there is nothing to learn."
    notes: queue.Queue = queue.Queue()

    def listener(note, velocity, channel, lane, status):
        if status != "filtered":  # respect the configured channel, ignore the old map
            notes.put((note, velocity))

    session.release_midi()  # some systems let only one program read the port
    try:
        midi = open_midi(session.config, session.args, queue.Queue(), listener)
        try:
            if midi.port_name is None:
                return f"Learning needs the kit: could not open a MIDI input ({midi.error})."
            session.caption(f"{brand.TITLE} - learn my pads")
            result = LearnScreen(
                session.surface, session.config, notes, f"MIDI: {midi.port_name}"
            ).run()
        finally:
            midi.close()
        if not result:
            return "Pad map not saved."
        try:
            saved.save({"midi_map": {str(n): lane for n, lane in sorted(result.items())}})
        except OSError as exc:
            return f"Could not save the pad map: {exc}"
        session.reload_config()
        return f"Learned {len(result)} notes."
    finally:
        session.reopen_midi()  # with the new map, if there is one


def played_songs(config: Config):
    """The songs with a history, the latest played first: each chart's path and
    chart, its notes and bar starts as they are played now, and its History."""
    from drumgame.chart.simplify import collapse_lanes
    from drumgame.chart.timing import beat_grid, chart_tempo_map, resolve_notes

    for path in charts_played():
        try:
            chart = load_chart(None if path is None else str(path))
        except (OSError, ValueError, KeyError):
            continue  # moved or deleted since
        tempo_map = chart_tempo_map(chart)
        notes = resolve_notes(collapse_lanes(chart.notes, config.layout), tempo_map)
        bars = [
            tempo_map.tick_to_seconds(b.tick)
            for b in beat_grid(chart.resolution, chart.time_signatures, chart.end_tick)
            if b.beat == 0
        ]
        yield path, chart, notes, bars, History(path, replay_fingerprint(chart, config))


def weak_spots_from_history(config: Config) -> LastRun | None:
    """The latest song played, from any session, that has something to practise."""
    for path, chart, notes, bars, past in played_songs(config):
        weak = past.weak_spots(notes, bars)
        if weak:
            return LastRun(chart, None if path is None else str(path), weak)
    return None


def recent_lane_misses(config: Config, songs: int = 8) -> dict[str, tuple[int, int]]:
    """For each drum, how often it was asked for and missed in the latest songs."""
    misses: dict[str, tuple[int, int]] = {}
    for _, _, notes, _, past in itertools.islice(played_songs(config), songs):
        lane_misses(past.recent(), notes, misses)
    return misses


def run_weak_spots(session: Session, scores) -> str:
    """Practise the weak spots of the last run. Returns a line to show if there are none."""
    last = session.last_run or weak_spots_from_history(session.config)
    if last is None:
        return "No weak spots yet: play a song all the way through, then come back."
    session.play_chart(last.chart, last.path, scores, practice=True, weak=last.weak)
    session.caption(brand.TITLE)
    return ""


def run_today(session: Session, scores) -> str:
    """Today's practice: the warm-ups screen with three drills already checked,
    picked for the drums you miss, then the weak bars of your latest song."""
    from drumgame.chart.today import plan
    from drumgame.game.results_view import LANE_NAMES
    from drumgame.game.screens.warmup import WarmupScreen

    today = plan(recent_lane_misses(session.config), datetime.date.today().toordinal())
    picker = WarmupScreen(session.surface, session.config)
    picker.sounds = session.sounds
    picker.title, picker.once = "TODAY'S PRACTICE", True  # on to the song afterwards
    picker.choose(today.names, today.bpm)
    if today.weak:
        drums = " and ".join(LANE_NAMES[lane].lower() for lane in today.weak)
        picker.note = f"For your {drums}"
    if run_sets(session, picker) and weak_spots_from_history(session.config):
        session.last_run = None  # the latest song's, from its history
        run_weak_spots(session, scores)
    return ""


def run_warmups(session: Session, state: dict) -> str:
    """Pick warm-ups and play them through, as often as the player likes. Returns a
    line to show afterwards (empty if there is nothing to say)."""
    from drumgame.game.screens.warmup import WarmupScreen

    picker = state.get("warmups")
    if picker is None:
        picker = state["warmups"] = WarmupScreen(session.surface, session.config)
        picker.sounds = session.sounds
    else:
        picker.config = session.config  # the settings may have changed since
        picker.set_screen(session.surface)
    run_sets(session, picker)
    return ""


def run_sets(session: Session, picker) -> bool:
    """Play what `picker` offers until the player leaves it. True if a set was
    played to the end and the window is still open."""
    from drumgame.chart.warmups import build_set
    from drumgame.game.screens.round import RoundScreen

    finished = False
    while (choice := picker.run()) is not None:
        names, bpm = choice
        number = 1
        while bpm is not None:  # round and round, for as long as they want
            screen, stats = session.play_chart(build_set(names, bpm), None)
            if screen.closed:
                picker.quit_requested = True
            if screen.closed or not screen.finished:
                break
            finished = True
            after = RoundScreen(session.surface, session.config)
            after.sounds = session.sounds
            after.offer(number, bpm, stats.accuracy)
            picker.bpm, number = bpm, number + 1
            bpm = after.run()
            picker.quit_requested = after.quit_requested
        if picker.quit_requested:
            break
        if picker.screen is not session.surface:
            picker.set_screen(session.surface)
        session.caption(brand.TITLE)
        if finished and picker.once:
            break
    if picker.quit_requested:
        session.quit_requested = True
    return finished and not picker.quit_requested


def run_settings(session: Session) -> str:
    """The settings screen. Saves what changed and returns a line to show afterwards."""
    from drumgame import saved
    from drumgame.game.screens.settings import SettingsScreen

    screen = SettingsScreen(session.surface, session.config)
    screen.sounds = session.sounds
    changes = screen.run()
    if screen.quit_requested:
        session.quit_requested = True
    if not changes:
        return ""
    try:
        for section, values in changes.items():
            saved.save_section(section, values)
    except OSError as exc:
        return f"Could not save the settings: {exc}"
    session.reload_config()
    return "Settings saved."


def show_intro(session, songs, scores, choice, mode: str = "") -> bool:
    """The song's details screen between the list and the game. True to play."""
    from drumgame.game.screens.intro import SongIntroScreen

    song, entry = choice
    index = min(songs.chart_index.get(song, 0), len(song.charts) - 1)
    best = scores.best(entry.path) if entry.path else None
    intro = SongIntroScreen(
        session.surface, session.config, song, entry, index, best,
        lambda size: songs.cover(song, size), mode,
    )  # fmt: skip
    intro.sounds = session.sounds
    go = intro.run()
    if intro.quit_requested:
        session.quit_requested = True
    return go


def chart_title(path: Path | None) -> str:
    """The name of a chart in the progress list, even if its file has gone."""
    if path is None:
        return "Built-in demo"
    try:
        return load_chart(str(path), None).title or path.stem
    except (OSError, ValueError, KeyError):
        return f"{path.parent.name}/{path.name}"


def run_progress(session: Session) -> None:
    from drumgame.game.screens.progress import ProgressScreen

    screen = ProgressScreen(session.surface, session.config, progress.load(), chart_title)
    screen.sounds = session.sounds
    screen.run()
    if screen.quit_requested:
        session.quit_requested = True


def switched_on(page):
    """`page` without the items whose feature is switched off."""
    items = tuple(
        i for i in page.items if i.action not in features.SHIPPED or features.enabled(i.action)
    )
    return replace(page, items=items)


def show_title(session: Session, hub) -> bool:
    """The title screen, once, before the main menu `hub`. False if the window
    was closed on it."""
    if not features.enabled("title_screen"):
        return True
    from drumgame.game.screens.title import TitleScreen

    number = version()
    title = TitleScreen(
        session.surface,
        session.config,
        hub,
        lambda: session.connected,
        f"v{number}" if number[:1].isdigit() else "",
    )
    title.sounds = session.sounds
    return title.run()


def import_report(zip_path: str, songs_dir: Path) -> str:
    """Unpack a zip from the command line and say how it went."""
    from drumgame.importer import ImportFailed, import_zip

    try:
        return import_zip(zip_path, songs_dir).summary()
    except ImportFailed as exc:
        return f"could not import: {exc}"


def run_import(session, root: Path) -> str:
    """The import screen. Returns a line for the menu to show."""
    from drumgame.game.screens.importer import ImportScreen

    screen = ImportScreen(session.surface, session.config, root)
    screen.sounds = session.sounds
    added = screen.run()
    if screen.quit_requested:
        session.quit_requested = True
    return (
        f"Added {added} song{'' if added == 1 else 's'}. They are in the song list now."
        if added
        else ""
    )


def run_download(session, root: Path) -> tuple[str, int]:
    """The Get songs screen. Returns a line for the menu and how many were added."""
    from drumgame.game.screens.download import DownloadScreen

    screen = DownloadScreen(session.surface, session.config, root, session.audio)
    screen.sounds = session.sounds
    added = screen.run()
    if screen.quit_requested:
        session.quit_requested = True
    words = f"Added {added} song{'' if added == 1 else 's'}. Press Play to find them."
    return (words if added else ""), added


def menu(config: Config, args) -> int:
    """The main menu: pages of choices, songs to play, setup and training."""
    from drumgame import saved
    from drumgame.game.pages import Navigator
    from drumgame.game.screens.hub import HubScreen
    from drumgame.game.screens.menu import MenuScreen
    from drumgame.library import demo_song, scan
    from drumgame.scores import Scores

    root = Path(args.songs)
    scores = Scores()
    for zip_path in getattr(args, "import_zips", []):
        print(import_report(zip_path, root))
    session = Session(config, args)
    state: dict = {"status": status_of(session), "songs": None}
    hubs: dict[str, HubScreen] = {}

    def song_screen() -> MenuScreen:
        """The song list, scanned the first time it is needed and then kept."""
        if state["songs"] is None:
            library = scan(root)
            for warning in library.warnings:
                print(f"warning: {warning}", file=sys.stderr)
            n = len(library.songs)
            print(f"{n} song{'' if n == 1 else 's'} in {root}")
            state["songs"] = MenuScreen(
                session.surface, session.config, [demo_song(), *library.songs], scores,
                session.audio, str(root),
            )  # fmt: skip
        screen = state["songs"]
        screen.sounds = session.sounds
        if screen.screen is not session.surface:  # the window changed while away
            screen.set_screen(session.surface)
        return screen

    def pick_and_play(
        practice: bool, trainer: bool = False, wait: bool = False, watch: bool = False
    ) -> None:
        songs = song_screen()
        while (choice := songs.run()) is not None:
            _song, entry = choice
            path = str(entry.path) if entry.path else None
            try:
                chart = load_chart(path, args.track)
            except (OSError, ValueError, KeyError) as exc:
                print(f"could not load {entry.path}: {exc}", file=sys.stderr)
                songs.show_message(
                    f"Could not load {entry.path.name if entry.path else 'chart'}: {exc}"
                )
                continue
            mode = "PRACTICE" if practice else ""
            mode = "SPEED TRAINER" if trainer else "WAIT MODE" if wait else mode
            if watch:
                mode = "REPLAY"
                matching = replay_fingerprint(chart, session.config)
                if replay.load(entry.path, matching) is None:
                    songs.show_message("No replay of this one yet: play it all the way through")
                    continue
            go = show_intro(session, songs, scores, choice, mode)
            if session.quit_requested:
                state["quit"] = True
                break
            if not go:
                continue  # back to the song list
            session.play_chart(chart, path, scores, practice, trainer, wait=wait, watch=watch)
            if songs.screen is not session.surface:
                songs.set_screen(session.surface)
            session.caption(brand.TITLE)
        if songs.quit_requested:
            state["quit"] = True

    def pick_and_edit() -> str:
        """Choose a chart and edit it. Returns a line for the menu."""
        songs = song_screen()
        while (choice := songs.run()) is not None:
            _song, entry = choice
            path = str(entry.path) if entry.path else None
            try:
                chart = load_chart(path, args.track)
            except (OSError, ValueError, KeyError) as exc:
                print(f"could not load {entry.path}: {exc}", file=sys.stderr)
                songs.show_message(f"Could not load the chart: {exc}")
                continue
            saved_to = run_editor(session, chart, path, root)
            if saved_to is not None:
                state["songs"] = None  # scan again, so that the copy is listed
                return f"Saved {saved_to.stem}. It is in the song list."
            break
        if songs.quit_requested:
            state["quit"] = True
        return ""

    newer = updates.Check(version())
    try:
        nav = Navigator()
        while not state.get("quit"):
            page = nav.page
            hub = hubs.get(page.id)
            if hub is None:
                first = not hubs
                hub = hubs[page.id] = HubScreen(
                    session.surface, session.config, switched_on(page), lambda: state["status"]
                )
                hub.sounds = session.sounds
                hub.new_version = lambda: newer.newer if session.config.check_updates else ""
                if first:
                    if not show_title(session, hub):
                        break
                    if hub.screen is not session.surface:  # resized on the title screen
                        hub.set_screen(session.surface)
                if first and "hints" not in saved.load_saved().get("video", {}):
                    hub.show_message("Press F1 to show or hide the controls")  # until used once
            elif hub.screen is not session.surface:
                hub.set_screen(session.surface)
            if session.config.check_updates:
                newer.start()
            item = hub.run()
            if hub.quit_requested:
                break
            if item is None:
                if not nav.back():
                    break
                continue
            if item.page:
                nav.open(item.page)
                continue
            message = ""
            if item.action == "quit":
                break
            if item.action == "play":
                pick_and_play(practice=False)
            elif item.action == "practise":
                pick_and_play(practice=True)
            elif item.action == "trainer":
                pick_and_play(practice=True, trainer=True)
            elif item.action == "wait":
                pick_and_play(practice=True, wait=True)
            elif item.action == "watch":
                pick_and_play(practice=False, watch=True)
            elif item.action == "weakspots":
                message = run_weak_spots(session, scores)
            elif item.action == "timingtest":
                from drumgame.chart.warmups import build

                session.play_chart(build("Timing test"), None)
                session.caption(brand.TITLE)
            elif item.action == "progress":
                run_progress(session)
                if session.quit_requested:
                    break
            elif item.action == "today":
                message = run_today(session, scores)
                if session.quit_requested:
                    break
            elif item.action == "warmups":
                message = run_warmups(session, state)
                if session.quit_requested:
                    break
            elif item.action == "download":
                message, added = run_download(session, root)
                if added:
                    state["songs"] = None  # rescan: there are new songs
                if session.quit_requested:
                    break
            elif item.action == "import":
                message = run_import(session, root)
                if state["songs"] is not None:
                    state["songs"] = None  # rescan: there may be new songs
                if session.quit_requested:
                    break
            elif item.action == "edit":
                message = pick_and_edit()
                if session.quit_requested:
                    break
            elif item.action == "record":
                saved_to = run_record(session, root)
                if session.quit_requested:
                    break
                if saved_to is not None:
                    state["songs"] = None  # scan again, so that it is listed
                    message = f"Saved {saved_to.stem}. Press Play to find it."
            elif item.action == "calibrate":
                message = run_calibration(session)
            elif item.action == "learn":
                message = run_learn(session)
            elif item.action == "settings":
                message = run_settings(session)
                if session.quit_requested:
                    break
            elif item.action == "reset" and hub.confirm(
                "Reset saved settings?",
                "This forgets the learned pad map and the calibration. "
                "Your config file is not touched.",
            ):
                removed = saved.reset()
                session.reload_config()
                session.reopen_midi()
                message = "Saved settings removed." if removed else "Nothing was saved."
            state["status"] = status_of(session)
            session.caption(brand.TITLE)
            if message:
                hub.show_message(message)
    finally:
        session.close()
    return 0


def learn(config: Config, args) -> int:
    from drumgame import saved
    from drumgame.game.screens.learn import LearnScreen

    notes: queue.Queue = queue.Queue()

    def listener(note, velocity, channel, lane, status):
        if status != "filtered":  # respect the configured channel, ignore the old map
            notes.put((note, velocity))

    midi = open_midi(config, args, queue.Queue(), listener)
    if midi.port_name is None:
        print(f"learn mode needs the kit: could not open a MIDI input ({midi.error})",
              file=sys.stderr)  # fmt: skip
        return 1
    import pygame

    from drumgame.game.display import open_display

    init_pygame()
    screen = open_display(config.width, config.height, config.fullscreen)
    try:
        pygame.display.set_caption(f"{brand.TITLE} - learn mode")
        result = LearnScreen(screen, config, notes, f"MIDI: {midi.port_name}").run()
    finally:
        midi.close()
        pygame.quit()
    if not result:
        print("note map not saved")
        return 0
    path = saved.save({"midi_map": {str(note): lane for note, lane in sorted(result.items())}})
    print(f"learned {len(result)} notes; saved to {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.list_ports:
        try:
            names = list_input_ports()
        except Exception as exc:
            print(f"MIDI backend unavailable: {exc}", file=sys.stderr)
            return 1
        print("\n".join(names) if names else "no MIDI input ports found")
        return 0

    if args.reset_saved:
        from drumgame import saved

        removed = saved.reset()
        print("saved note map and calibration removed" if removed else "nothing was saved")
        return 0
    if not 0.5 <= args.speed <= 1.0:
        print("--speed must be between 0.5 and 1", file=sys.stderr)
        return 2

    try:
        config = load_config(args.config, config_overrides(args))
    except (OSError, ValueError, KeyError) as exc:
        print(f"bad config: {exc}", file=sys.stderr)
        return 2

    if args.monitor:
        return monitor(config, args)
    if args.learn:
        return learn(config, args)
    if args.calibrate:
        return calibrate(config, args)
    if args.record:
        return record(config, args)
    if args.edit:
        return edit(config, args)
    if args.detect_tempo:
        return report_tempo(config, args.detect_tempo)

    if args.chart is None and not args.save_chart and not args.export:
        return menu(config, args)

    try:
        chart = load_chart(args.chart, args.track)
    except (OSError, ValueError, KeyError) as exc:
        print(f"could not load {args.chart}: {exc}", file=sys.stderr)
        return 2
    if args.save_chart:
        chart.save(args.save_chart)
        print(f"wrote {args.save_chart} ({len(chart.notes)} notes)")
        return 0
    if args.export:
        return export(chart, args.chart, args.export)
    return play(config, args, chart, args.chart)


if __name__ == "__main__":
    sys.exit(main())
