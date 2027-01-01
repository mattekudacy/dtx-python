"""Configuration: bundled defaults, overlaid with the user's TOML file."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from drumgame.game.judge import HitWindows
from drumgame.input.mapping import parse_note_map
from drumgame.lanes import LANES, LAYOUTS, Layout
from drumgame.saved import load_saved

# The UI scales to the window, but below this the text is too small to read.
MIN_WIDTH, MIN_HEIGHT = 640, 360
HIT_SOUND_MODES = ("keyboard", "always", "off")
DRUM_KITS = ("song", "built-in")
SONG_VIDEO_MODES = ("background", "window", "off")
VIDEO_BRIGHTNESS = (20, 100)


def user_config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "drumgame" / "config.toml"


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Config:
    midi_port: str
    midi_channel: int | None  # 0-based index, None = any
    debounce_s: float
    keyboard: dict[str, str]  # key name -> lane
    midi_map: dict[int, str]
    windows: HitWindows
    sample_rate: int
    audio_buffer: int
    audio_offset_s: float
    metronome: bool
    width: int
    height: int
    fps: int
    fullscreen: bool
    ui_scale: float
    scroll_seconds: float
    reduce_motion: bool
    layout: Layout
    diagnostics: bool = False
    check_updates: bool = True
    music_volume: int = 100
    click_volume: int = 100
    hit_volume: int = 80
    hit_sounds: str = "keyboard"
    menu_volume: int = 50
    hints: bool = False  # show the key hints along the bottom (F1 toggles)
    drum_kit: str = "song"
    song_video: str = "background"
    video_brightness: int = 55  # percent; behind the lanes only
    visual_offset_s: float = 0.0  # positive draws earlier; judging is not affected
    stage_failure: bool = False  # an empty gauge ends the song

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Config:
        inp, judge, audio, video = d["input"], d["judge"], d["audio"], d["video"]
        channel = int(inp["midi_channel"])
        if not 0 <= channel <= 16:
            raise ValueError("input.midi_channel must be 0 (any) or 1-16")
        keyboard = {k: v for k, v in inp["keyboard"].items() if v != ""}
        for key, lane in keyboard.items():
            if lane not in LANES:
                raise ValueError(f"unknown lane {lane!r} for key {key!r}")
        if video["layout"] not in LAYOUTS:
            raise ValueError(f"video.layout must be one of {sorted(LAYOUTS)}")
        if int(video["width"]) < MIN_WIDTH or int(video["height"]) < MIN_HEIGHT:
            raise ValueError(f"video size must be at least {MIN_WIDTH}x{MIN_HEIGHT}")
        if not 0.5 <= float(video["ui_scale"]) <= 2.0:
            raise ValueError("video.ui_scale must be between 0.5 and 2.0")
        if float(video["scroll_seconds"]) <= 0:
            raise ValueError("video.scroll_seconds must be positive")
        volumes = {}
        for key, default in (
            ("music_volume", 100),
            ("click_volume", 100),
            ("hit_volume", 80),
            ("menu_volume", 50),
        ):
            volumes[key] = int(audio.get(key, default))
            if not 0 <= volumes[key] <= 100:
                raise ValueError(f"audio.{key} must be between 0 and 100")
        drum_kit = str(audio.get("drum_kit", "song"))
        if drum_kit not in DRUM_KITS:
            raise ValueError(f"audio.drum_kit must be one of {list(DRUM_KITS)}")
        hit_sounds = str(audio.get("hit_sounds", "keyboard"))
        if hit_sounds not in HIT_SOUND_MODES:
            raise ValueError(f"audio.hit_sounds must be one of {list(HIT_SOUND_MODES)}")
        song_video = str(video.get("song_video", "background"))
        if song_video not in SONG_VIDEO_MODES:
            raise ValueError(f"video.song_video must be one of {list(SONG_VIDEO_MODES)}")
        brightness = int(video.get("video_brightness", 55))
        low, high = VIDEO_BRIGHTNESS
        if not low <= brightness <= high:
            raise ValueError(f"video.video_brightness must be between {low} and {high}")
        layout = LAYOUTS[video["layout"]]
        if video.get("lane_order"):
            layout = layout.with_order(tuple(video["lane_order"]))
        return cls(
            midi_port=str(inp["midi_port"]),
            midi_channel=channel - 1 if channel else None,
            debounce_s=float(inp["debounce_ms"]) / 1000,
            keyboard=keyboard,
            midi_map=parse_note_map(d["midi_map"]),
            windows=HitWindows(float(judge["perfect_ms"]) / 1000, float(judge["good_ms"]) / 1000),
            sample_rate=int(audio["sample_rate"]),
            audio_buffer=int(audio["buffer"]),
            audio_offset_s=float(audio["offset_ms"]) / 1000,
            metronome=bool(audio["metronome"]),
            width=int(video["width"]),
            height=int(video["height"]),
            fps=int(video["fps"]),
            fullscreen=bool(video["fullscreen"]),
            ui_scale=float(video["ui_scale"]),
            scroll_seconds=float(video["scroll_seconds"]),
            reduce_motion=bool(video["reduce_motion"]),
            layout=layout,
            diagnostics=bool(video.get("diagnostics", False)),
            music_volume=volumes["music_volume"],
            click_volume=volumes["click_volume"],
            hit_volume=volumes["hit_volume"],
            hit_sounds=hit_sounds,
            menu_volume=volumes["menu_volume"],
            hints=bool(video.get("hints", False)),
            drum_kit=drum_kit,
            song_video=song_video,
            video_brightness=brightness,
            visual_offset_s=float(video.get("visual_offset_ms", 0)) / 1000,
            check_updates=bool(d.get("updates", {}).get("check", True)),
            stage_failure=bool(d.get("game", {}).get("stage_failure", False)),
        )


def default_dict() -> dict[str, Any]:
    text = resources.files("drumgame").joinpath("data/default.toml").read_text("utf-8")
    return tomllib.loads(text)


def load_config(path: str | Path | None = None, overrides: dict[str, Any] | None = None) -> Config:
    """Layers, later ones winning: bundled defaults, the user file (`path`, or
    the XDG location if it exists), what the game saved itself (learned note
    map, calibration), then `overrides` from the command line."""
    data = default_dict()
    if path is not None:
        data = _merge(data, tomllib.loads(Path(path).read_text("utf-8")))
    elif user_config_path().is_file():
        data = _merge(data, tomllib.loads(user_config_path().read_text("utf-8")))
    saved = load_saved()
    if isinstance(saved.get("midi_map"), dict):
        # A learned map describes the whole kit: it replaces the map rather
        # than being laid over the default one.
        data["midi_map"] = saved["midi_map"]
    if isinstance(saved.get("audio"), dict) and "offset_ms" in saved["audio"]:
        data["audio"]["offset_ms"] = saved["audio"]["offset_ms"]
    _apply_saved_settings(data, saved)
    if overrides:
        data = _merge(data, overrides)
    return Config.from_dict(data)


def _apply_saved_settings(data: dict[str, Any], saved: dict[str, Any]) -> None:
    """What the settings screen saves. Values that do not make sense are ignored,
    so a hand-edited saved.json cannot stop the game from starting."""
    audio = saved.get("audio")
    if isinstance(audio, dict):
        for key in ("music_volume", "click_volume", "hit_volume", "menu_volume"):
            value = audio.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100:
                data["audio"][key] = value
        if audio.get("drum_kit") in DRUM_KITS:
            data["audio"]["drum_kit"] = audio["drum_kit"]
        if audio.get("hit_sounds") in HIT_SOUND_MODES:
            data["audio"]["hit_sounds"] = audio["hit_sounds"]
    updates = saved.get("updates")
    if isinstance(updates, dict) and isinstance(updates.get("check"), bool):
        data.setdefault("updates", {})["check"] = updates["check"]
    game = saved.get("game")
    if isinstance(game, dict) and isinstance(game.get("stage_failure"), bool):
        data.setdefault("game", {})["stage_failure"] = game["stage_failure"]
    video = saved.get("video")
    if isinstance(video, dict):
        scroll = video.get("scroll_seconds")
        if isinstance(scroll, (int, float)) and not isinstance(scroll, bool) and scroll > 0:
            data["video"]["scroll_seconds"] = scroll
        for key in ("reduce_motion", "diagnostics", "hints"):
            if isinstance(video.get(key), bool):
                data["video"][key] = video[key]
        if video.get("song_video") in SONG_VIDEO_MODES:
            data["video"]["song_video"] = video["song_video"]
        bright = video.get("video_brightness")
        low, high = VIDEO_BRIGHTNESS
        if isinstance(bright, int) and not isinstance(bright, bool) and low <= bright <= high:
            data["video"]["video_brightness"] = bright
        visual = video.get("visual_offset_ms")
        if (
            isinstance(visual, (int, float))
            and not isinstance(visual, bool)
            and -500 <= visual <= 500
        ):
            data["video"]["visual_offset_ms"] = visual
        layout = video.get("layout")
        if layout in LAYOUTS:
            if layout != data["video"]["layout"]:
                data["video"]["lane_order"] = []  # an order written for the other layout
            data["video"]["layout"] = layout
    keys = saved.get("input", {}).get("keyboard") if isinstance(saved.get("input"), dict) else None
    if isinstance(keys, dict) and all(isinstance(k, str) and v in LANES for k, v in keys.items()):
        data["input"]["keyboard"] = dict(keys)  # a rebound keyboard replaces the whole map
