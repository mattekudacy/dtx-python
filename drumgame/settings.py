"""The values the settings screen edits, and how each one steps. No pygame in
here (key names are plain strings)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from drumgame.config import DRUM_KITS, HIT_SOUND_MODES, SONG_VIDEO_MODES, VIDEO_BRIGHTNESS, Config
from drumgame.lanes import LANES, LAYOUTS

OFFSET_RANGE = (-500, 500)
VOLUMES = ("music_volume", "click_volume", "hit_volume", "menu_volume")
SCROLL_RANGE = (0.5, 4.0)
# Keys the game itself uses: pause and quit, restart, fullscreen, the overlay,
# and the practice keys. Drum keys cannot take these.
RESERVED_KEYS = frozenset(
    (
        "escape",
        "return",
        "enter",
        "backspace",
        "f11",
        "f1",
        "f2",
        "f3",
        "[",
        "]",
        "1",
        "2",
        "3",
        "w",
        "a",
        "m",
    )
)


@dataclass
class Settings:
    offset_ms: int
    scroll_seconds: float
    layout: str
    reduce_motion: bool
    keyboard: dict[str, str] = field(default_factory=dict)  # key name -> lane
    diagnostics: bool = False
    music_volume: int = 100
    click_volume: int = 100
    hit_volume: int = 80
    hit_sounds: str = "keyboard"
    menu_volume: int = 50
    drum_kit: str = "song"
    song_video: str = "background"
    video_brightness: int = 55
    visual_offset_ms: int = 0
    check_updates: bool = True
    stage_failure: bool = False

    @classmethod
    def from_config(cls, config: Config) -> Settings:
        return cls(
            round(config.audio_offset_s * 1000),
            round(config.scroll_seconds, 1),
            config.layout.name,
            config.reduce_motion,
            dict(config.keyboard),
            config.diagnostics,
            config.music_volume,
            config.click_volume,
            config.hit_volume,
            config.hit_sounds,
            config.menu_volume,
            config.drum_kit,
            config.song_video,
            config.video_brightness,
            round(config.visual_offset_s * 1000),
            config.check_updates,
            config.stage_failure,
        )

    def copy(self) -> Settings:
        return Settings(
            self.offset_ms,
            self.scroll_seconds,
            self.layout,
            self.reduce_motion,
            dict(self.keyboard),
            self.diagnostics,
            self.music_volume,
            self.click_volume,
            self.hit_volume,
            self.hit_sounds,
            self.menu_volume,
            self.drum_kit,
            self.song_video,
            self.video_brightness,
            self.visual_offset_ms,
            self.check_updates,
            self.stage_failure,
        )

    def step_offset(self, direction: int, big: bool = False) -> None:
        lo, hi = OFFSET_RANGE
        self.offset_ms = max(lo, min(hi, self.offset_ms + direction * (10 if big else 1)))

    def step_visual_offset(self, direction: int, big: bool = False) -> None:
        lo, hi = OFFSET_RANGE
        value = self.visual_offset_ms + direction * (10 if big else 1)
        self.visual_offset_ms = max(lo, min(hi, value))

    def step_scroll(self, direction: int, big: bool = False) -> None:
        lo, hi = SCROLL_RANGE
        value = self.scroll_seconds + direction * (0.5 if big else 0.1)
        self.scroll_seconds = round(max(lo, min(hi, value)), 1)

    def step_layout(self, direction: int) -> None:
        names = sorted(LAYOUTS)
        self.layout = names[(names.index(self.layout) + direction) % len(names)]

    def step_volume(self, which: str, direction: int, big: bool = False) -> None:
        """Change one of the volumes in `VOLUMES` by 5 (20 when big)."""
        if which not in VOLUMES:
            raise KeyError(which)
        value = getattr(self, which) + direction * (20 if big else 5)
        setattr(self, which, max(0, min(100, value)))

    def step_hit_sounds(self, direction: int) -> None:
        self.hit_sounds = HIT_SOUND_MODES[
            (HIT_SOUND_MODES.index(self.hit_sounds) + direction) % len(HIT_SOUND_MODES)
        ]

    def step_drum_kit(self, direction: int) -> None:
        self.drum_kit = DRUM_KITS[(DRUM_KITS.index(self.drum_kit) + direction) % len(DRUM_KITS)]

    def step_song_video(self, direction: int) -> None:
        at = SONG_VIDEO_MODES.index(self.song_video)
        self.song_video = SONG_VIDEO_MODES[(at + direction) % len(SONG_VIDEO_MODES)]

    def step_video_brightness(self, direction: int, big: bool = False) -> None:
        low, high = VIDEO_BRIGHTNESS
        value = self.video_brightness + direction * (20 if big else 5)
        self.video_brightness = max(low, min(high, value))

    def toggle_diagnostics(self) -> None:
        self.diagnostics = not self.diagnostics

    def toggle_motion(self) -> None:
        self.reduce_motion = not self.reduce_motion

    def toggle_updates(self) -> None:
        self.check_updates = not self.check_updates

    def toggle_failure(self) -> None:
        self.stage_failure = not self.stage_failure

    def keys_for(self, lane: str) -> list[str]:
        return sorted(k for k, v in self.keyboard.items() if v == lane)

    def assign(self, lane: str, key: str) -> str:
        """Make `key` play `lane` and nothing else, replacing the lane's old key(s).
        Returns "" or, when the key was another lane's, a note saying it moved.
        Raises ValueError for a key the game keeps for itself."""
        if lane not in LANES:
            raise ValueError(f"unknown lane {lane!r}")
        name = key.lower() if len(key) > 1 else key
        if not name:
            raise ValueError("that key has no name")
        if name.lower() in RESERVED_KEYS:
            raise ValueError(f"{name} is used by the game itself")
        note = ""
        previous = self.keyboard.get(name)
        if previous and previous != lane:
            note = f"{name} was {previous.replace('_', ' ')}"
        self.keyboard = {k: v for k, v in self.keyboard.items() if v != lane and k != name}
        self.keyboard[name] = lane
        return note

    def clear(self, lane: str) -> None:
        self.keyboard = {k: v for k, v in self.keyboard.items() if v != lane}

    def changes(self, original: Settings) -> dict[str, dict[str, Any]]:
        """The saved.json sections that differ from `original`, each holding only
        what changed (the keyboard as a whole map)."""
        out: dict[str, dict[str, Any]] = {}
        audio: dict[str, Any] = {}
        if self.offset_ms != original.offset_ms:
            audio["offset_ms"] = self.offset_ms
        for key in (*VOLUMES, "hit_sounds", "drum_kit"):
            if getattr(self, key) != getattr(original, key):
                audio[key] = getattr(self, key)
        if audio:
            out["audio"] = audio
        video: dict[str, Any] = {}
        if self.scroll_seconds != original.scroll_seconds:
            video["scroll_seconds"] = self.scroll_seconds
        if self.layout != original.layout:
            video["layout"] = self.layout
        if self.reduce_motion != original.reduce_motion:
            video["reduce_motion"] = self.reduce_motion
        if self.diagnostics != original.diagnostics:
            video["diagnostics"] = self.diagnostics
        for key in ("song_video", "video_brightness", "visual_offset_ms"):
            if getattr(self, key) != getattr(original, key):
                video[key] = getattr(self, key)
        if video:
            out["video"] = video
        if self.check_updates != original.check_updates:
            out["updates"] = {"check": self.check_updates}
        if self.stage_failure != original.stage_failure:
            out["game"] = {"stage_failure": self.stage_failure}
        if self.keyboard != original.keyboard:
            out["input"] = {"keyboard": dict(self.keyboard)}
        return out
