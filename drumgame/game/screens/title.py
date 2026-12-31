"""The title screen, shown once when the game starts.

The entrance is a count-in, timed in beats of the menu track. On a dark stage two
drumsticks click four times, and each click turns on more of the lights. The name
is then spoken: "Drum" slams down on its word, the toms play a fill while the
mascot jumps in, and "Freaks" lands on its word with a crash, full light, confetti
and the first note of the music. After that the band plays on, everything moving
with the beat, until a key, a click or a pad. Leaving wipes to the main menu,
with the mascot and the logo flying to their places there.

Every picture is worked out from the time alone (see `draw`), so any moment can
be drawn, and skipping is only moving the clock.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable

import pygame

from drumgame.config import Config
from drumgame.game import art, menu_music, svg, theme, title_art, ui
from drumgame.game.kit_art import Kit, Piece
from drumgame.game.menu_music import BEAT_S, FIRST_HIT_S
from drumgame.game.screens.base import Screen
from drumgame.game.screens.hub import STATUS_H, HubScreen, logo_size, make_logo
from drumgame.lanes import LANES

# The entrance, in seconds from the start. The two words of the spoken name are
# exactly three beats of the music apart, so everything can sit on its beat.
CLICKS = tuple(n * BEAT_S for n in (1, 2, 3, 4))
DRUM_AT = 5 * BEAT_S
LAND_AT = 8 * BEAT_S  # "Freaks", the crash and the first note of the music
DRUM_IN_CLIP_S = 0.27  # where the first word is loudest in the recording
VOICE_AT = DRUM_AT - DRUM_IN_CLIP_S
MUSIC_AT = LAND_AT - FIRST_HIT_S
JUMP_AT = LAND_AT - 1.15 * BEAT_S  # the mascot sets off, to land with the logo
PROMPT_AT = LAND_AT + 2 * BEAT_S
SLAM_S = 0.2  # how long a word takes to come down
EXIT_S = 0.62
GRACE_S = 0.35  # a press just after the landing was meant to skip to it, not to leave
STALE_S = 0.12  # a drum sound later than this is left out

# What the kit plays, by half beats counted from the landing.
FILL: dict[int, tuple[str, ...]] = {
    -6: ("kick",), -4: ("snare",), -3: ("tom_hi",), -2: ("tom_mid",), -1: ("tom_floor",),
}  # fmt: skip
PHRASE = 32  # half beats before the pattern comes round again

SLAM_SCALES = (3.0, 2.5, 2.1, 1.75, 1.45, 1.2)
PULSE_SCALES = (1.0, 1.0125, 1.025, 1.0375, 1.05)
SWAY = tuple(a / 2 for a in range(-4, 5))  # degrees the mascot is drawn at
IGNORED_KEYS = {
    pygame.K_LSHIFT, pygame.K_RSHIFT, pygame.K_LCTRL, pygame.K_RCTRL, pygame.K_LALT,
    pygame.K_RALT, pygame.K_LMETA, pygame.K_RMETA, pygame.K_CAPSLOCK, pygame.K_NUMLOCK,
    pygame.K_PRINTSCREEN, pygame.K_UNKNOWN,
}  # fmt: skip


def struck(step: int) -> tuple[str, ...]:
    """The lanes hit on half beat `step` from the landing: a fill before it, a
    crash on it, then a rock beat with a fill at the end of every phrase."""
    if step < 0:
        return FILL.get(step, ())
    at = step % PHRASE
    if at == 0:
        return ("kick", "crash_l", "ride")
    if at >= PHRASE - 4:
        return (("snare",), ("tom_hi",), ("tom_mid",), ("tom_floor",))[at - PHRASE + 4]
    if at % 2:
        return ()
    if at % 4 == 0:
        return ("kick", "hihat")
    return ("snare", "hihat")


def since(lane: str, beat: float) -> float:
    """Seconds since `lane` was last hit, at `beat` from the landing; large if
    that is more than four beats ago."""
    step = math.floor(beat * 2)
    for back in range(9):
        if lane in struck(step - back):
            return (beat - (step - back) / 2) * BEAT_S
    return 99.0


def back_out(k: float) -> float:
    """0 to 1, going a little past the end and settling."""
    k = max(0.0, min(1.0, k)) - 1
    return 1 + 2.2 * k**3 + 1.2 * k**2


def smooth(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


class TitleScreen(Screen):
    pad_keys = dict.fromkeys(LANES, "Enter")  # any pad will do

    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        hub: HubScreen | None = None,
        kit_connected: Callable[[], bool] = lambda: True,
        version: str = "",
    ) -> None:
        self.hub = hub  # the main menu, which leaving wipes to
        self.kit_connected = kit_connected
        self.version = version
        self.music = menu_music.MUSIC
        self.quit_requested = False  # the window was closed
        self._start: float | None = None  # when the entrance began, on the real clock
        self._exit: float | None = None  # when the player chose to go on
        self._footer: pygame.Surface | None = None
        self._cues: list[tuple[float, tuple[str, ...]]] = []
        self._spoken = self._playing = self._skipped = False
        super().__init__(screen, config)

    # -- pictures ------------------------------------------------------------

    def arrange(self) -> None:
        size = w, h = self.screen.get_size()
        px, text = self.px, self.text
        self.middle = (w // 2, h - px(420))  # of the big cymbal, and of the lights
        self.backdrop = theme.Backdrop(size, stage=(0.5, self.middle[1] / h))
        self.kit = Kit(size, text)
        self.confetti = title_art.Confetti(size, text)
        self.shade = title_art.shade(size, px(250))

        gong = svg.render(title_art.gong_svg(px(600)), (px(600), px(600)))
        self.gongs = [pygame.transform.smoothscale_by(gong, k / 6) for k in range(1, 6)] + [gong]

        picture = art.mascot_surface(px(800), px(690))
        self.mascot = picture
        self.sway: list[pygame.Surface] = []
        if picture is not None:
            self.sway = [pygame.transform.rotozoom(picture, a, 1.0) for a in SWAY]

        big = logo_size(text, min(px(800), w - px(60)), 330)
        whole = make_logo(text, big)
        self.logo_center = (w // 2, h - px(222))
        box = whole.get_bounding_rect()
        middle = (box.centerx, box.centery)
        self.logo = whole.subsurface(box).copy()
        self.pulses = [pygame.transform.smoothscale_by(self.logo, k) for k in PULSE_SCALES]
        self.words = []
        for i in (0, 1):
            alone = make_logo(text, big, (i,))
            rect = alone.get_bounding_rect()
            word = alone.subsurface(rect).copy()
            off = (rect.centerx - middle[0], rect.centery - middle[1])
            self.words.append((word, off))
        self.slams = [
            [pygame.transform.smoothscale_by(word, k) for k in SLAM_SCALES]
            for word, _off in self.words
        ]
        self.band = self._glint_band(px(150), self.pulses[-1].get_height())

        self._dark: list[pygame.Surface] | None = None  # only the entrance needs these
        self._sticks: title_art.Sticks | None = None
        self._hole: pygame.Surface | None = None
        if self._start is not None and self.at(time.perf_counter()) < LAND_AT + 1:
            self._prepare_entrance()
        if self._exit is not None:
            self._exit = -1e9  # the window changed on the way out: just go

    def _prepare_entrance(self) -> None:
        size = self.screen.get_size()
        lit = pygame.Surface(size).convert()
        self.backdrop.draw(lit)
        self._dark = title_art.dark_stages(size, self.text, self.kit, lit)
        self._sticks = title_art.Sticks(self.px(440))
        self._hole = pygame.Surface(size).convert()
        self._hole.set_colorkey((255, 0, 255))

    @staticmethod
    def _glint_band(width: int, height: int) -> pygame.Surface:
        """A slanted streak, to be cut to the shape of the letters."""
        band = pygame.Surface((width, height), pygame.SRCALPHA)
        lean = width * 0.45
        for x0, x1 in ((0.05, 0.38), (0.45, 0.53)):
            a, b = x0 * width, x1 * width
            shape = [(a + lean, 0), (b + lean, 0), (b, height), (a, height)]
            pygame.draw.polygon(band, (255, 255, 255, 170), shape)
        return band

    # -- time ----------------------------------------------------------------

    def at(self, now: float) -> float:
        """How far into the entrance `now` is, in seconds."""
        return 0.0 if self._start is None else now - self._start

    def begin(self, now: float) -> None:
        self._start = now
        self.music.prepare()
        landing = ("kick", "crash_l", "crash_r")
        self._cues = [(t, ("click",)) for t in CLICKS]
        self._cues += [(LAND_AT + step * BEAT_S / 2, lanes) for step, lanes in FILL.items()]
        self._cues.append((LAND_AT, landing))
        if self.config.reduce_motion:
            self._cues.clear()
            self._start = now - PROMPT_AT - 1
            return
        if self._dark is None:
            self._prepare_entrance()
        # Pictures made when first drawn: draw them now, so that no frame waits for them.
        self._draw_prompt(PROMPT_AT + 1, False)
        for i in range(12):
            self._draw_spark((0, 0), i / 12)
        if self.hub is not None:
            self.hub.draw(now)

    def skip(self, now: float) -> None:
        """Go straight to the landing."""
        self._start = now - LAND_AT
        self._skipped = True
        self._playing = False  # and bring the music to the same place

    def leave(self, now: float) -> None:
        self._exit = now
        self.pad_keys = {}  # further hits are swallowed, not kept for the main menu
        self.music.hush()
        self.sounds.lock()
        if self.config.reduce_motion or self.hub is None:
            self._exit = now - EXIT_S
            return
        if self.hub.screen is not self.screen:
            self.hub.set_screen(self.screen)
        self.hub.draw(now)  # for a picture of the status bar, which slides in
        w, h = self.screen.get_size()
        tall = self.px(STATUS_H) + self.px(5)  # with the line along its top
        bar = pygame.Rect(0, h - tall, w, tall)
        self._footer = self.screen.subsurface(bar).copy()

    def press(self, now: float) -> None:
        """A key, a click or a pad."""
        if self._exit is not None:
            return
        t = self.at(now)
        if t < LAND_AT:
            self.skip(now)
        elif self._skipped or t >= LAND_AT + GRACE_S:
            self.leave(now)

    def sound(self, now: float) -> None:
        """Start whatever is due to be heard."""
        t = self.at(now)
        audio = self.sounds.audio
        soon = t + (audio.latency_s if audio is not None else 0.0)
        while self._cues and self._cues[0][0] <= soon:
            due, names = self._cues.pop(0)
            if t - due < STALE_S:
                for name in names:
                    if name == "click":
                        self.sounds.play("hh_pedal")
                    else:
                        self.sounds.play(name)
        if not self._spoken and soon >= VOICE_AT:
            self._spoken = self.music.announce()
        if not self._playing and soon >= MUSIC_AT:
            late = soon - MUSIC_AT
            self._playing = self.music.start(FIRST_HIT_S if self.config.reduce_motion else late)
        self.background_music = self._playing  # from here it loops as in any menu

    def beat(self, now: float) -> float:
        """Beats since the landing (before it, negative): the music's own count once
        it is playing, so that what is seen stays with what is heard."""
        t = self.at(now)
        heard = self.music.beats(now) if t > LAND_AT + 0.2 else None
        # (when the track comes round again there is a moment before its first sound)
        return (t - LAND_AT) / BEAT_S if heard is None or heard < 0 else heard

    # -- running -------------------------------------------------------------

    def _pressed(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.KEYDOWN:
            return event.key != pygame.K_F11 and event.key not in IGNORED_KEYS
        return event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 2, 3)

    def run(self, max_seconds: float | None = None) -> bool:
        """Show the title until the player goes on (True) or closes the window (False)."""
        frame_clock = pygame.time.Clock()
        started = time.perf_counter()
        self.begin(started)
        self._start = (self._start or 0.0) + time.perf_counter() - started  # drawing takes a while
        while True:
            resized = None
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.quit_requested = True
                    self.music.hush()
                    return False
                if self._pressed(event):
                    self.press(time.perf_counter())
                elif event.type == pygame.VIDEORESIZE:
                    resized = event  # only the last one: a new size takes a while to draw
                else:
                    self.system_event(event)
            if resized is not None:
                self.system_event(resized)
            now = time.perf_counter()
            if self._exit is not None and now - self._exit >= EXIT_S:
                return True
            self.sound(now)
            self.draw(now)
            self.present(idle_hide=True)
            frame_clock.tick(60)
            if max_seconds is not None and now - started >= max_seconds:
                self.music.hush()
                return True

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float) -> None:
        still = self.config.reduce_motion
        t = self.at(now)
        beat = 0.0 if still else self.beat(now)
        gone = 0.0 if self._exit is None else max(0.0, min(1.0, (now - self._exit) / EXIT_S))
        shake = (0, 0) if still else self._shake(t)
        self._draw_stage(t, beat, still)
        self._draw_gong(t, beat, still, shake)
        if not still:
            self._draw_rings(t)
        paper = 14.0 if still else t - LAND_AT
        if paper > 0 and not gone:
            self.confetti.draw_rain(self.screen, paper)
        if gone:
            self._draw_kit(t, beat, still, shake)
            self._draw_wipe(now, gone)
        self._draw_mascot(now, t, beat, still, shake, gone)
        if not gone:
            if paper > 0:
                self.shade.set_alpha(round(255 * min(1.0, paper / 0.3)))
                foot = self.screen.get_height() - self.shade.get_height()
                self.screen.blit(self.shade, (0, foot))
            self._draw_kit(t, beat, still, shake)
            self.confetti.draw_shot(self.screen, paper)
        self._draw_logo(now, t, beat, still, shake, gone)
        if not still:
            self._draw_sticks(t)
        if not gone:
            self._draw_prompt(t, still)

    def _shake(self, t: float) -> tuple[int, int]:
        """The jolt of a word landing."""
        x = y = 0.0
        for at, size in ((DRUM_AT, 7), (LAND_AT, 15)):
            age = t - at
            if 0 <= age < 0.5:
                fade = size * math.exp(-8 * age)
                x += fade * math.sin(age * 61)
                y += fade * math.cos(age * 47)
        return round(x * self.text.scale), round(y * self.text.scale)

    def _draw_stage(self, t: float, beat: float, still: bool) -> None:
        screen = self.screen
        if still:
            self.backdrop.draw(screen)
            return
        w, h = screen.get_size()
        full = math.hypot(w / 2, max(self.middle[1], h - self.middle[1])) + 4
        opened = self._opening(t, full)
        if opened > 0 or self._dark is None:
            hop = abs(math.sin(math.pi * beat / 2))  # the crowd jumps every other beat
            self.backdrop.draw(screen, max(0.01, t * 2.5), hop)
            if opened >= full or self._dark is None:
                return
        assert self._dark is not None and self._hole is not None
        lit = sum(t >= c for c in CLICKS)
        if opened <= 0:
            screen.blit(self._dark[lit], (0, 0))
            return
        # the lights come up as a circle that opens from the middle
        self._hole.blit(self._dark[lit], (0, 0))
        pygame.draw.circle(self._hole, (255, 0, 255), self.middle, opened)
        screen.blit(self._hole, (0, 0))
        rim = self.px(16)
        pygame.draw.circle(screen, theme.VERMILION, self.middle, opened + rim, rim + 2)
        pygame.draw.circle(screen, theme.YELLOW, self.middle, opened + rim // 3, rim // 2 + 2)

    def _opening(self, t: float, full: float) -> float:
        """How wide the circle of light is, in pixels."""
        first = self.px(292)
        if t < DRUM_AT:
            return 0.0
        if t < LAND_AT:
            return first * back_out((t - DRUM_AT) / 0.3)
        k = (t - LAND_AT) / 0.34
        return full if k >= 1 else first + (full - first) * ui.ease_out(k)

    def _draw_gong(self, t: float, beat: float, still: bool, shake: tuple[int, int]) -> None:
        age = t - LAND_AT + 0.05
        if age <= 0:
            return
        k = 1.0 if still else back_out(age / 0.36)
        gong = self.gongs[max(0, min(len(self.gongs) - 1, round(k * len(self.gongs)) - 1))]
        x, y = self.middle
        self.screen.blit(gong, gong.get_rect(center=(x + shake[0] // 2, y + shake[1] // 2)))

    def _draw_rings(self, t: float) -> None:
        """Shock waves out of the landing."""
        far = self.px(980)
        for at, color, width in (
            (DRUM_AT, theme.WHITE, 26),
            (LAND_AT, theme.WHITE, 60),
            (LAND_AT + 0.09, theme.CYAN, 34),
        ):
            k = (t - at) / 0.55
            if 0 < k < 1:
                r = round(far * ui.ease_out(k))
                thick = max(1, round(self.px(width) * (1 - k) ** 1.5))
                pygame.draw.circle(self.screen, color, self.logo_center, r, thick)

    def _draw_kit(self, t: float, beat: float, still: bool, shake: tuple[int, int]) -> None:
        hits = []

        def state(piece: Piece) -> tuple[float, int, int] | None:
            spot = piece.spot
            k = 1.0 if still else (t - CLICKS[spot.lit - 1]) / 0.32
            if k <= 0:
                return None
            # each comes up from below the stage, so nothing is seen without its foot
            drop = round(self.px(spot.y + spot.size) * (1 - back_out(k))) if k < 1 else 0
            age = 99.0 if still else since(spot.lane, beat)
            if age < 0.3:
                hits.append((piece, age))
            return age, shake[0], max(0, drop)

        self.kit.draw(self.screen, state)
        for piece, age in hits:
            self._draw_hit(piece, age)

    def _draw_hit(self, piece: Piece, age: float) -> None:
        """Strokes thrown out from what was just hit."""
        spot = piece.spot
        if spot.kind == "kick":  # its head lights up; the rest of it is behind other things
            return
        k = ui.ease_out(age / 0.3)
        px = self.px
        x, y = piece.at
        width = max(1, round(px(9) * (1 - k)))
        wide = spot.size * 0.5
        color = ui.LANE_COLORS[spot.lane]
        for i in range(9):
            a = math.pi * (1 + (i + 0.5) / 9)  # over the top half
            ca, sa = math.cos(a), math.sin(a)
            inner, outer = 14 + 26 * k, 34 + 34 * k  # how far off its edge
            pygame.draw.line(
                self.screen, art.WHITE if i % 2 else color,
                (x + px((wide + inner) * ca), y + px((wide * 0.34 + inner) * sa)),
                (x + px((wide + outer) * ca), y + px((wide * 0.34 + outer) * sa)), width,
            )  # fmt: skip

    def _draw_mascot(
        self, now: float, t: float, beat: float, still: bool, shake: tuple[int, int], gone: float
    ) -> None:
        if self.mascot is None or t < JUMP_AT:
            return
        w, h = self.screen.get_size()
        px = self.px
        foot = (w // 2 + px(6), h + px(14))
        if gone and self.hub is not None:
            self._fly(self.mascot, foot, art.mascot_surface(*self.hub.mascot_box()),
                      self.hub.mascot_foot(now, False), gone)  # fmt: skip
            return
        picture = self.mascot
        rise = 1.0
        if not still:
            # up from below the stage, higher than their place, and down on the beat
            k = (t - JUMP_AT) / (LAND_AT - JUMP_AT)
            rise = ui.ease_out(k / 0.72) * 1.07 - 0.07 * smooth((k - 0.72) / 0.28)
            bob = abs(math.sin(math.pi * beat)) if t > LAND_AT else 0.0
            lean = math.sin(math.pi * beat / 2) if t > LAND_AT else 0.0
            i = round((lean + 1) / 2 * (len(self.sway) - 1))
            picture = self.sway[i]
            foot = (foot[0] + shake[0], foot[1] + shake[1] - round(px(10) * bob))
        y = foot[1] + round((1 - rise) * self.mascot.get_height())
        self.screen.blit(picture, picture.get_rect(midbottom=(foot[0], y)))

    def _fly(self, picture, start, final, end, gone: float) -> None:
        """`picture`, standing at `start`, on its way to being `final` at `end`."""
        k = smooth(gone)
        size = picture.get_size()
        if final is not None:
            size = tuple(
                round(a + (b - a) * k) for a, b in zip(size, final.get_size(), strict=True)
            )
            picture = pygame.transform.scale(final if k > 0.5 else picture, size)
        at = (round(start[0] + (end[0] - start[0]) * k), round(start[1] + (end[1] - start[1]) * k))
        self.screen.blit(picture, picture.get_rect(midbottom=at))

    def _draw_logo(
        self, now: float, t: float, beat: float, still: bool, shake: tuple[int, int], gone: float
    ) -> None:
        x, y = self.logo_center
        if gone and self.hub is not None:
            foot = (x, y + self.logo.get_height() // 2)
            self._fly(self.logo, foot, self.hub.logo(), self.hub.logo_rect().midbottom, gone)
            return
        x, y = x + shake[0], y + shake[1]
        if still or t >= LAND_AT:
            pulse = 0.0
            if not still:
                age = (beat % 1) * BEAT_S
                strong = 1.0 if int(beat) % 4 == 0 else 0.55
                pulse = strong * math.exp(-9 * age)
            logo = self.pulses[round(pulse * (len(self.pulses) - 1))]
            rect = logo.get_rect(center=(x, y))
            self.screen.blit(logo, rect)
            if not still:
                self._draw_glint(logo, rect, (t - LAND_AT - 0.7) % 4.2)
            return
        for i, at in enumerate((DRUM_AT, LAND_AT)):
            word, off = self.words[i]
            k = (t - at + SLAM_S) / SLAM_S
            if k <= 0:
                continue
            scale = 1.0
            if k < 1:
                step = min(len(SLAM_SCALES) - 1, int(k * len(SLAM_SCALES)))
                word, scale = self.slams[i][step], SLAM_SCALES[step]
                word.set_alpha(round(255 * min(1.0, 0.25 + k)))
            center = (x + round(off[0] * scale), y + round(off[1] * scale))
            self.screen.blit(word, word.get_rect(center=center))

    def _draw_glint(self, logo: pygame.Surface, rect: pygame.Rect, age: float) -> None:
        """A streak of light running along the letters."""
        k = age / 0.75
        if not 0 <= k < 1:
            return
        bw = self.band.get_width()
        at = pygame.Rect(round((logo.get_width() + bw) * k) - bw, 0, bw, logo.get_height())
        part = at.clip(logo.get_rect())
        if part.w <= 0:
            return
        shine = logo.subsurface(part).copy()
        shine.fill((255, 255, 255, 0), special_flags=pygame.BLEND_RGBA_MAX)
        shine.blit(self.band, (at.x - part.x, 0), special_flags=pygame.BLEND_RGBA_MULT)
        self.screen.blit(shine, (rect.x + part.x, rect.y))

    def _draw_sticks(self, t: float) -> None:
        """The count-in: two sticks clicking together over the stage."""
        if self._sticks is None or t > DRUM_AT + 0.3:
            return
        x, y = self.screen.get_width() // 2, self.screen.get_height() - self.px(400)
        # how far from the nearest click: they close fast and spring apart
        ahead = min((c - t for c in CLICKS if c >= t), default=9.0)
        behind = min((t - c for c in CLICKS if c <= t), default=9.0)
        closed = max(1 - ahead / 0.11, math.exp(-14 * behind), 0.0)
        enter = ui.ease_out(t / 0.26)
        away = max(0.0, (t - CLICKS[-1] - 0.14) / 0.24)  # then they are thrown up, out of sight
        drop = (1 - enter) * self.px(520) - away**2 * self.px(900)
        if behind < 0.22:
            self._draw_spark((x, y - self.px(6)), behind / 0.22)
        self._sticks.draw(self.screen, (x, y + round(drop)), closed)

    def _draw_spark(self, at: tuple[int, int], k: float) -> None:
        side = self.px(300 * (0.5 + 0.5 * ui.ease_out(k)))
        steps = 6  # sizes, so that few are drawn from SVG
        side = max(8, round(side * steps / self.px(300)) * self.px(300) // steps)
        spark = art.icon_surface("sparkle", side, side, theme.YELLOW)
        spark.set_alpha(round(255 * (1 - k)))
        self.screen.blit(spark, spark.get_rect(center=at))

    def _draw_prompt(self, t: float, still: bool) -> None:
        age = t - PROMPT_AT
        if age < 0:
            return
        screen, px = self.screen, self.px
        w, h = screen.get_size()
        slide = 1.0 if still else ui.ease_out(age / 0.3)
        words = "PRESS ENTER OR HIT A PAD" if self.kit_connected() else "PRESS ENTER"
        lift = 0 if still else round(px(4) * math.sin(age * math.tau / 1.52))
        y = h - px(42) + round(px(110) * (1 - slide)) - lift
        size = 50
        plate = pygame.Rect(0, 0, self.text.width(words, size, True) + px(74), px(54))
        plate.center = (w // 2, y)
        art.button(screen, plate, theme.VERMILION, self.text.scale, True, 20)
        ui.fancy(self.text, screen, words, size, (w // 2, y), ui.CHROME_FILL, "center")
        if self.version:
            self.text.draw(screen, self.version, ui.CAPTION, (w - px(16), px(10)),
                           ui.TEXT_DIM, "topright")  # fmt: skip

    def _draw_wipe(self, now: float, gone: float) -> None:
        """The main menu's stage coming in from the right behind slanted bands."""
        hub = self.hub
        if hub is None:
            return
        screen, px = self.screen, self.px
        w, h = screen.get_size()
        lean = px(200)
        bands = ((theme.WHITE, 26), (theme.YELLOW, 70), (theme.VERMILION, 120), (art.INDIGO, 90))
        total = sum(px(b) for _c, b in bands)
        x = w - (w + lean + total) * smooth(gone * 1.05)  # the front edge, at the foot
        behind = x + total
        rows = 24
        if behind < w:
            if self._hole is None or self._hole.get_size() != (w, h):
                self._hole = pygame.Surface((w, h)).convert()
            self._hole.set_colorkey(None)
            hub.backdrop.draw(self._hole, now)
            for i in range(rows):
                y0, y1 = h * i // rows, h * (i + 1) // rows
                left = max(0, round(behind + lean * (1 - (y0 + y1) / 2 / h) - px(14)))
                if left < w:
                    screen.blit(self._hole, (left, y0), (left, y0, w - left, y1 - y0))
        at = x
        for color, width in bands:
            end = at + px(width)
            pygame.draw.polygon(screen, color, [(at + lean, 0), (end + lean, 0), (end, h), (at, h)])
            at = end
        if self._footer is not None:
            rise = ui.ease_out(gone * 1.4 - 0.4)
            screen.blit(self._footer, (0, h - round(self._footer.get_height() * rise)))
