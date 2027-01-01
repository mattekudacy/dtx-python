"""The STAGE FAILED scene, in the order it happens: a flash, the stopped game
drains of colour and cracks like a burst drumhead, two sticks snap and fly, the
words slam down a letter at a time, the last one works loose, the mascot sags
into view and a card counts up how far you got."""

from __future__ import annotations

import itertools
import math
import random

import pygame

from drumgame.game import art, chrome, ui

FILL: ui.Stops = ((0.0, (255, 200, 200)), (0.35, (255, 104, 96)), (0.62, (236, 36, 52)),
                  (0.64, (190, 12, 40)), (1.0, (136, 4, 38)))  # fmt: skip
OUTLINE = (30, 0, 22)
RED = (220, 24, 52)
DRAIN_S = 0.6  # the colour goes
CRACK_S = 0.35  # the cracks reach the edges
SLAM_S = 0.16  # one letter, from huge to its place
WORDS = (("STAGE", 0.35, 0.07), ("FAILED", 0.85, 0.09))  # word, first letter, gap
LOOSE_AT = 2.0  # the last letter gives way
MASCOT_AT = 0.9
CARD_AT = 1.7
COUNT_S = 1.1  # the card's bar fills
EMBERS = 70
SHARDS = 26


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


class FailedScene:
    """One failure, laid out for one window size. `draw` it each frame with the
    seconds since it happened; the first call keeps what is on screen as the
    backdrop."""

    def __init__(self, size: tuple[int, int], text: ui.Text, still: bool = False) -> None:
        self.size, self.text, self.still = size, text, still
        self.backdrop: pygame.Surface | None = None
        self._hung: tuple[float, pygame.Surface] | None = None  # the swinging letter
        w, h = size
        rng = random.Random(7)  # the same break every time
        self._cracks = [self._crack(rng, i) for i in range(11)]
        self._embers = [(rng.random(), rng.random(), rng.uniform(0.03, 0.11),
                         rng.uniform(2, 5)) for _ in range(EMBERS)]  # fmt: skip
        self._shards = [(rng.uniform(0, math.tau), rng.uniform(0.25, 1.0), rng.uniform(6, 22),
                         rng.uniform(-9, 9)) for _ in range(SHARDS)]  # fmt: skip
        mascot = art.mascot_surface(round(w * 0.40), round(h * 0.80))
        self.mascot = None if mascot is None else self._gloomy(mascot)
        # with a mascot on the left, the words and the card keep to the right
        self.centre = round(w * (0.64 if self.mascot else 0.5))
        self.letters = self._set_words()
        self._sticks = [self._stick(i) for i in range(4)]
        self._settled = [
            pygame.transform.rotozoom(tile, (3, -4, 2, -2, 4)[i % 5], 1.0)
            for i, (tile, *_) in enumerate(self.letters)
        ]

    def reset(self) -> None:
        """Ready for another failure: forget the picture it kept."""
        self.backdrop = self._hung = None

    # -- made once -----------------------------------------------------------

    def _crack(self, rng: random.Random, i: int) -> list[tuple[float, float]]:
        w, h = self.size
        angle = i / 11 * math.tau + rng.uniform(-0.2, 0.2)
        x, y = w / 2, h * 0.44
        points = [(x, y)]
        reach = math.hypot(w, h) / 2
        for _ in range(8):
            angle += rng.uniform(-0.35, 0.35)
            x += math.cos(angle) * reach / 7
            y += math.sin(angle) * reach / 7
            points.append((x, y))
        return points

    @staticmethod
    def _gloomy(mascot: pygame.Surface) -> pygame.Surface:
        grey = pygame.transform.grayscale(mascot)
        grey.fill((170, 130, 185, 255), special_flags=pygame.BLEND_RGBA_MULT)
        return pygame.transform.rotozoom(grey, 5, 1.0)

    def _set_words(self) -> list[tuple[pygame.Surface, float, float, float]]:
        """(letter, centre x, centre y, when it lands) for both words."""
        w, h = self.size
        text, px = self.text, self.text.px
        room = min(w - px(60), 2 * (w - self.centre) - px(30))
        size = ui.GRADE + 40
        while size > ui.VALUE and text.width("FAILED", size, True) > room:
            size -= 6
        out = []
        for row, (word, first, gap) in enumerate(WORDS):
            advances = [text.width(ch, size, True) for ch in word]
            x = self.centre - sum(advances) / 2 + (row - 0.5) * px(36)
            line = text.font(size, True).get_linesize()
            y = h * 0.17 + row * line * 0.84
            for i, (ch, adv) in enumerate(zip(word, advances, strict=True)):
                tile = pygame.Surface((adv + px(70), line + px(40)), pygame.SRCALPHA)
                ui.fancy(text, tile, ch, size, tile.get_rect().center, FILL, "center", OUTLINE)
                out.append((tile, x + adv / 2, y, first + i * gap))
                x += adv
        return out

    def _stick(self, i: int) -> pygame.Surface:
        """Half of a snapped drumstick: the tip end (even) or the grip (odd)."""
        px = self.text.px
        length, thick = px(190), px(20)
        s = pygame.Surface((length, thick * 2), pygame.SRCALPHA)
        top, bottom, mid = thick // 2, thick // 2 + thick, thick
        jag = [(length - px(26), top), (length - px(6), top + px(6)), (length - px(22), mid),
               (length, mid + px(5)), (length - px(20), bottom)]  # fmt: skip
        body = [(px(12), top), *jag, (px(12), bottom), (px(2), mid)]
        pygame.draw.polygon(s, (222, 172, 104), body)
        pygame.draw.line(s, (250, 214, 150), (px(14), top + px(4)), (length - px(30), top + px(4)),
                         max(1, px(4)))  # fmt: skip
        pygame.draw.polygon(s, OUTLINE, body, max(2, px(4)))
        if i % 2 == 0:
            pygame.draw.circle(s, (222, 172, 104), (px(12), mid), px(13))
            pygame.draw.circle(s, OUTLINE, (px(12), mid), px(13), max(2, px(4)))
        return s

    def _keep(self, screen: pygame.Surface) -> None:
        """The stopped game, as it was and drained to a dark red. Both are
        opaque, which keeps them cheap to put up every frame."""
        self.backdrop = pygame.Surface(self.size).convert()
        self.backdrop.blit(screen, (0, 0))
        self._sunk = pygame.transform.grayscale(self.backdrop).convert()
        self._sunk.fill((96, 62, 80), special_flags=pygame.BLEND_MULT)
        self._sunk.fill((34, 0, 12), special_flags=pygame.BLEND_ADD)

    # -- every frame ---------------------------------------------------------

    def draw(
        self,
        screen: pygame.Surface,
        t: float,
        title: str,
        reached: float,
        combo: int,
        hints: str,
    ) -> None:
        if self.still:
            t = 60.0  # everything has happened
        if self.backdrop is None:
            self._keep(screen)
        self._draw_backdrop(screen, t)
        self._draw_cracks(screen, t)
        self._draw_embers(screen, t)
        self._draw_mascot(screen, t)
        self._draw_sticks(screen, t)
        self._draw_words(screen, t)
        self._draw_card(screen, t, title, reached, combo, hints)
        self._draw_flash(screen, t)

    def _shake(self, t: float) -> tuple[int, int]:
        """The jolt of the failure itself and of each letter landing."""
        if self.still:
            return 0, 0
        force = 30 * _clamp(1 - t / 0.5)
        for _tile, _x, _y, at in self.letters:
            since = t - at - SLAM_S
            if 0 <= since < 0.14:
                force = max(force, 14 * (1 - since / 0.14))
        f = self.text.px(force)
        return round(f * math.sin(t * 97)), round(f * math.cos(t * 83))

    def _draw_backdrop(self, screen: pygame.Surface, t: float) -> None:
        assert self.backdrop is not None
        drain = _clamp(t / DRAIN_S)
        dx, dy = self._shake(t)
        if dx or dy:
            screen.fill(OUTLINE)
        screen.blit(self._sunk, (dx, dy))
        if drain < 1:
            self.backdrop.set_alpha(round(255 * (1 - drain)))
            screen.blit(self.backdrop, (dx, dy))

    def _draw_cracks(self, screen: pygame.Surface, t: float) -> None:
        px = self.text.px
        grown = _clamp(t / CRACK_S)
        cooled = _clamp(t - 0.7)  # dimmer once the words arrive, so that they read
        color = ui.mix((255, 74, 88), (128, 22, 48), cooled)
        dx, dy = self._shake(t)
        for points in self._cracks:
            upto = grown * (len(points) - 1)
            shown = [(x + dx, y + dy) for x, y in points[: int(upto) + 1]]
            if len(shown) < 2:
                continue
            for i, (a, b) in enumerate(itertools.pairwise(shown)):
                wide = max(1, px(11 - i * 1.3))
                pygame.draw.line(screen, OUTLINE, a, b, wide + px(6))
                pygame.draw.line(screen, color, a, b, wide)

    def _draw_embers(self, screen: pygame.Surface, t: float) -> None:
        if self.still:
            return
        w, h = self.size
        px = self.text.px
        for x, phase, speed, side in self._embers:
            y = (phase + t * speed) % 1.0
            sway = math.sin(t * 2 + phase * 20) * px(14)
            d = max(2, px(side))
            color = RED if side > 3.5 else (255, 130, 60)
            pygame.draw.rect(screen, color, (x * w + sway, y * h, d, d))

    def _draw_mascot(self, screen: pygame.Surface, t: float) -> None:
        if self.mascot is None or t < MASCOT_AT:
            return
        w, h = self.size
        px = self.text.px
        k = ui.ease_out((t - MASCOT_AT) / 0.8)
        sigh = 0 if self.still else math.sin(t * 1.6) * px(5)
        rect = self.mascot.get_rect(midbottom=(w * 0.21, h + px(50) + (1 - k) * h + sigh))
        screen.blit(self.mascot, rect)
        if k < 1:
            return
        for i in range(5):  # lines of gloom over the mascot's head
            x = rect.centerx - px(60) + i * px(30)
            y = rect.top + px(10) + (i % 2) * px(14)
            pygame.draw.line(screen, (120, 130, 255), (x, y), (x, y + px(46)), max(2, px(5)))
        drop = 0.0 if self.still else (t * 0.7) % 1.0
        cx, cy = rect.centerx + px(110), rect.top + px(110) + drop * px(60)
        pygame.draw.circle(screen, (150, 214, 255), (cx, cy), px(13))
        tip = [(cx - px(12), cy - px(4)), (cx, cy - px(34)), (cx + px(12), cy - px(4))]
        pygame.draw.polygon(screen, (150, 214, 255), tip)

    def _draw_sticks(self, screen: pygame.Surface, t: float) -> None:
        """The two pairs of halves fly from the middle, spinning, and fall."""
        if self.still or t > 2.4:
            return
        w, h = self.size
        for i, stick in enumerate(self._sticks):
            side = -1 if i < 2 else 1
            vx = side * w * (0.20 + 0.14 * (i % 2))
            vy = -h * (0.95 if i % 2 else 0.6)
            x = w / 2 + vx * t
            y = h * 0.45 + vy * t + h * 0.95 * t * t
            turned = pygame.transform.rotate(stick, side * (t * 420 + i * 55))
            screen.blit(turned, turned.get_rect(center=(x, y)))
        burst = ui.ease_out(t / 0.9)
        if burst < 1:
            for angle, far, side_px, spin in self._shards:
                r = burst * far * w * 0.55
                x = w / 2 + math.cos(angle) * r
                y = h * 0.45 + math.sin(angle) * r + t * t * h * 0.3
                d = self.text.px(side_px) * (1 - burst)
                a = spin * t
                pts = [(x + math.cos(a + k * 2.1) * d, y + math.sin(a + k * 2.1) * d)
                       for k in range(3)]  # fmt: skip
                pygame.draw.polygon(screen, (255, 210, 200), pts)

    def _draw_words(self, screen: pygame.Surface, t: float) -> None:
        dx, dy = self._shake(t)
        last = len(self.letters) - 1
        for i, (tile, x, y, at) in enumerate(self.letters):
            if t < at:
                continue
            k = _clamp((t - at) / SLAM_S)
            if k < 1:
                zoom = 1 + 2.2 * (1 - k) ** 2
                big = pygame.transform.rotozoom(tile, (1 - k) * (14 if i % 2 else -14), zoom)
                big.set_alpha(round(255 * k))
                screen.blit(big, big.get_rect(center=(x, y)))
                continue
            if i == last and t > LOOSE_AT:  # it swings down from its top left corner
                since = t - LOOSE_AT
                wobble = math.exp(-since * 2.4) * math.cos(since * 9)
                swing = 38.0 if self.still else 38 * (1 - wobble)
                corner = pygame.math.Vector2(tile.get_size()) * 0.22
                pivot = pygame.math.Vector2(x, y) - corner
                centre = pivot + corner.rotate(swing)
                if self._hung is None or abs(swing - self._hung[0]) > 0.4:
                    self._hung = (swing, pygame.transform.rotozoom(tile, -swing, 1.0))
                hung = self._hung[1]
                screen.blit(hung, hung.get_rect(center=(centre.x + dx, centre.y + dy)))
                continue
            turned = self._settled[i]
            screen.blit(turned, turned.get_rect(center=(x + dx, y + dy)))

    def _draw_card(
        self,
        screen: pygame.Surface,
        t: float,
        title: str,
        reached: float,
        combo: int,
        hints: str,
    ) -> None:
        if t < CARD_AT:
            return
        w, h = self.size
        text, px = self.text, self.text.px
        k = ui.ease_out((t - CARD_AT) / 0.4)
        card = pygame.Rect(0, 0, min(px(580), 2 * (w - self.centre) - px(40)), px(136))
        card.midtop = (self.centre, h * 0.68 + (1 - k) * h * 0.4)
        art.plate(screen, card, text.scale, edge=RED, lit=0.4)
        room = card.width - px(48)
        text.draw(screen, text.fit(title, ui.BODY + 2, room, True), ui.BODY + 2,
                  (card.centerx, card.top + px(26)), ui.TEXT, "center", display=True)  # fmt: skip
        grown = _clamp((t - CARD_AT - 0.3) / COUNT_S)
        value = _clamp(reached) * ui.ease_out(grown)
        bar = pygame.Rect(card.left + px(24), card.top + px(52), room - px(110), px(22))
        pygame.draw.rect(screen, ui.TRACK, bar)
        pygame.draw.rect(screen, art.ORANGE, (bar.left, bar.top, round(bar.w * value), bar.h))
        text.draw(screen, f"{value * 100:.0f}%", ui.VALUE, (card.right - px(24), bar.centery),
                  art.GOLD, "midright", display=True)  # fmt: skip
        words = f"You got {reached * 100:.0f}% of the way.  Best combo {combo}."
        text.draw(screen, text.fit(words, ui.CAPTION, room), ui.CAPTION,
                  (card.centerx, card.top + px(106)), ui.TEXT_DIM, "center")  # fmt: skip
        chrome.key_hints_block(screen, text, hints, (card.centerx, card.bottom + px(34)),
                               card.width, px(36), "center", ui.TEXT, always=True)  # fmt: skip

    def _draw_flash(self, screen: pygame.Surface, t: float) -> None:
        if self.still or t > 0.25:
            return
        flash = pygame.Surface(self.size)
        flash.fill((255, 220, 220) if t < 0.06 else RED)
        flash.set_alpha(round(230 * (1 - t / 0.25)))
        screen.blit(flash, (0, 0))
