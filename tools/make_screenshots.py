#!/usr/bin/env python3
"""Render the README's pictures: screenshots of each screen and a short GIF of play.

    uv run --with pillow python tools/make_screenshots.py          # writes docs/img/

Everything is drawn headless (SDL's dummy video driver) with invented songs and
generated cover art, so no copyrighted charts or pictures end up in the repo,
and the game's own config and saved settings are never read. The GIF drives
the real play screen with a fake clock and scripted hits, one frame at a time,
so it comes out the same every run. Pillow is only needed for the GIF.
"""

from __future__ import annotations

import argparse
import math
import os
import queue
import random
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIZE = (1280, 720)


def isolate() -> Path:
    """Point every config and data location at an empty temp folder, and use SDL's dummy driver."""
    home = Path(tempfile.mkdtemp(prefix="drumgame-shots-"))
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        os.environ[var] = str(home)
    return home


def make_cover(path: Path, hue: int, title: str) -> None:
    """An invented jacket: a striped sunset, a drum head of a sun and the title."""
    import pygame

    from drumgame.game import ui

    side = 400
    rng = random.Random(hue)

    def color(h: float, s: int, v: int) -> pygame.Color:
        c = pygame.Color(0)
        c.hsva = (h % 360, s, v, 100)
        return c

    surf = pygame.Surface((side, side))
    for y in range(side):
        surf.fill(color(hue + 60 * y / side, 80, 30 + 65 * y // side), (0, y, side, 1))
    for _ in range(40):
        at = (rng.randint(0, side), rng.randint(0, side // 2))
        pygame.draw.circle(surf, (255, 255, 255), at, rng.choice((1, 1, 2, 3)))
    sun = (side // 2, 190)
    for radius, shade in ((132, color(hue + 160, 70, 100)), (108, (255, 255, 255)),
                          (96, color(hue + 190, 80, 100))):  # fmt: skip
        pygame.draw.circle(surf, shade, sun, radius)
    for k in range(6):  # the sun sets in stripes
        y = sun[1] + 20 + k * 20
        surf.fill(
            color(hue + 60 * y / side, 80, 30 + 65 * y // side), (40, y, side - 80, 3 + k * 2)
        )
    for k, x in enumerate(range(-20, side, 46)):  # a skyline
        top = 300 - rng.randint(0, 46)
        surf.fill(color(hue + 20, 85, 16 + 6 * (k % 2)), (x, top, 44, side - top))
    text = ui.Text(1.0)
    size = 66
    while size > 24 and text.width(title, size, True) > side - 40:
        size -= 2
    ui.fancy(text, surf, title, size, (side // 2, 350), ui.CHROME_FILL, "center")
    pygame.image.save(surf, str(path))


def songs(folder: Path):
    from drumgame.chart.demo import rock_beat  # noqa: F401  (keeps the import path honest)
    from drumgame.library import ChartEntry, SongEntry, demo_song

    rows = [
        ("Neon Skyline", "Violet Circuit", 142, 30, [("Easy", 22), ("Normal", 48), ("Hard", 71)]),
        ("Afterglow Drive", "Mira Okada", 128, 140, [("Easy", 25), ("Hard", 66)]),
        (
            "Static Hearts",
            "The Low Fidelity",
            160,
            210,
            [("Normal", 55), ("Hard", 82), ("Master", 94)],
        ),
        ("Chrome Lullaby", "Kestrel", 96, 90, [("Easy", 15), ("Normal", 38)]),
        ("Midnight Relay", "Violet Circuit", 174, 270, [("Hard", 78)]),
        ("Paper Moon", "Sora & the Wires", 110, 180, [("Easy", 28), ("Normal", 52), ("Hard", 69)]),
    ]
    out = [demo_song()]
    for i, (title, artist, bpm, hue, charts) in enumerate(rows):
        cover = folder / f"cover{i}.png"
        make_cover(cover, hue, title)
        entries = tuple(
            ChartEntry(label, folder / f"{i}-{label}.dtx", level) for label, level in charts
        )
        out.append(SongEntry(title, artist, entries, folder, cover, None, float(bpm)))
    return out


def scripted_run(screen, until: float, seed: int = 4):
    """Play `screen` up to song time `until` with scripted hits. Returns a function
    that advances one frame; the clock and wall time are fake and advance together."""
    from drumgame.input.events import HitEvent

    rng = random.Random(seed)
    clock = {"t": 1000.0}
    screen.clock._time_fn = lambda: clock["t"]
    screen.clock.start(0.0)
    plan = []
    for n in screen.judge.notes:
        if rng.random() < 0.94:
            plan.append((n.time + rng.gauss(0.006, 0.02), n.lane))
    plan.sort()
    state = {"i": 0}

    def step(dt: float) -> float:
        clock["t"] += dt
        now = screen.clock.now()
        while state["i"] < len(plan) and plan[state["i"]][0] <= now:
            t, lane = plan[state["i"]]
            screen.hits.put(HitEvent(clock["t"] - (now - t), lane, 100, "midi"))
            state["i"] += 1
        screen._drain_hits(clock["t"])
        for res in screen.judge.update(now):
            screen.highway.register(res.lane, res.judgement, clock["t"])
        if now >= screen.end_time:
            screen.finished = True
        return now

    return step, clock


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "img")
    ap.add_argument("--no-gif", action="store_true", help="screenshots only (no Pillow needed)")
    args = ap.parse_args()
    home = isolate()
    args.out.mkdir(parents=True, exist_ok=True)

    import pygame

    pygame.display.init()
    pygame.font.init()

    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game import chrome
    from drumgame.game.display import open_display
    from drumgame.game.judge import Judgement
    from drumgame.game.pages import PAGES
    from drumgame.game.screens.hub import HubScreen, Status
    from drumgame.game.screens.menu import MenuScreen
    from drumgame.game.screens.play import CLEAR_S, PlayScreen
    from drumgame.game.screens.settings import SettingsScreen
    from drumgame.game.screens.title import TitleScreen
    from drumgame.game.screens.warmup import WarmupScreen
    from drumgame.input.keyboard_in import KeyboardInput
    from drumgame.scores import Best, Scores

    config = load_config()
    config.metronome = False  # no "no audio device" warning in the pictures
    surface = open_display(*SIZE, False)
    chrome.set_hints(True)  # as after F1, so each picture shows its keys

    def sprinkle(at: tuple[int, int]) -> None:
        """Draw the drumstick cursor over the picture, with a trail of dust behind it."""
        from drumgame.game import pointer

        cursor = pointer.Pointer()
        cursor.dust = pointer.Dust(seed=3)
        for i in range(46):
            x, y = at[0] - 200 + 200 * math.sin(i / 14), at[1] + 70 - 70 * math.cos(i / 9)
            cursor.update((int(x), int(y)), False, i / 60, False)
        cursor.draw(surface, (int(x), int(y)), 1.0, 46 / 60, False)

    def save(name: str, cursor: tuple[int, int] | None = None) -> None:
        if cursor is not None:
            sprinkle(cursor)
        pygame.image.save(surface, str(args.out / name))
        print("wrote", args.out / name)

    # the title screen, a few seconds after the logo landed
    title = TitleScreen(surface, config)
    title.begin(100.0)
    title.draw(106.1)
    save("title.png")

    # main menu and training page
    status = Status("MIDI: TD-17", True, -12.0, True)
    for page, name in (("main", "menu.png"), ("training", "training.png")):
        hub = HubScreen(surface, config, PAGES[page], lambda: status)
        hub.selected = 1 if page == "main" else 0
        hub._born = -10.0  # long open: the buttons have finished sliding in
        hub.draw(2.0)
        save(name, (1225, 612) if page == "main" else None)

    # song list
    folder = home / "songs"
    folder.mkdir()
    library = songs(folder)
    scores = Scores(home / "scores.json")
    scores.record(library[1].charts[2].path, Best(48210, 0.947, "A", 312))
    scores.record(library[1].charts[0].path, Best(30100, 0.88, "B", 180))
    scores.record(library[3].charts[1].path, Best(52000, 0.97, "S", 400))
    menu = MenuScreen(surface, config, library, scores, None, str(folder))
    menu.selected = menu.songs.index(library[1])
    menu.chart_index[library[1]] = 2
    menu._born = -10.0
    menu._focus = float(menu.selected)  # the list has settled
    menu.draw(2.0)
    save("songs.png", (1150, 590))

    # the details screen between the list and the game
    from drumgame.game.screens.intro import SongIntroScreen

    chosen = library[1]
    details = SongIntroScreen(surface, config, chosen, chosen.charts[2], 2,
                              scores.best(chosen.charts[2].path),
                              lambda size: menu.cover(chosen, size))  # fmt: skip
    details._started = 100.0
    details.draw(101.4, 1.4)
    save("intro.png")

    # play, paused, results
    hits: queue.Queue = queue.Queue()
    chart = rock_beat(bars=8, bpm=120)
    play = PlayScreen(surface, chart, config, hits, KeyboardInput(hits, {}), "MIDI: TD-17", True)
    play.start()
    step, clock = scripted_run(play, 99)
    now = 0.0
    while now < 6.4:
        now = step(1 / 60)
    play.highway.register("snare", Judgement.PERFECT, clock["t"], 0.0)
    play.highway.register("hihat", Judgement.GOOD, clock["t"] - 0.06, -0.03)
    play.draw(now, clock["t"])
    save("play.png")
    play.toggle_pause()
    play.draw(now, clock["t"])
    save("pause.png")
    play.toggle_pause()
    while now < play.end_time + 0.1:
        now = step(1 / 30)
    play.finished = True
    play._finish_wall = clock["t"] - 0.8  # the STAGE CLEAR window, 0.8 s after the song ended
    play.draw(now, clock["t"])
    save("stageclear.png")
    play._finish_wall = clock["t"] - CLEAR_S - 4.8  # the grade has just been stamped
    play.draw(now, clock["t"])
    save("score.png")
    play._finish_wall = None  # then the finished page
    play.draw(now, clock["t"])
    save("results.png")

    # settings and warm-ups
    settings = SettingsScreen(surface, config)
    settings.row = 5
    settings.draw(2.0)
    save("settings.png")
    warm = WarmupScreen(surface, config)
    warm.group = 1
    warm.row = [e.name for e in warm.listed].index("Paradiddles")
    warm.checked = ["Paradiddles", "Five stroke roll", "Shuffle", "Paradiddle fill"]
    warm.draw(2.0)
    save("warmups.png")

    if not args.no_gif:
        make_gif(args.out / "play.gif", config, hits)
    return 0


def make_gif(path: Path, config, hits) -> None:
    """A few seconds of the play screen, from scripted hits, as an animated GIF."""
    import pygame
    from PIL import Image

    from drumgame.chart.demo import rock_beat
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    surface = open_display(800, 450, False)
    play = PlayScreen(
        surface,
        rock_beat(bars=8, bpm=120),
        config,
        hits,
        KeyboardInput(hits, {}),
        "MIDI: TD-17",
        True,
    )
    play.start()
    step, clock = scripted_run(play, 99, seed=9)
    fps, seconds, warmup = 15, 6, 3.0
    now = 0.0
    while now < warmup:  # let the combo and score build before the first frame
        now = step(1 / 60)
    shots = []
    for _ in range(fps * seconds):
        for _ in range(4):  # judge in small steps, draw once
            now = step(1 / fps / 4)
        play.draw(now, clock["t"])
        raw = pygame.image.tobytes(surface, "RGB")
        shots.append(Image.frombytes("RGB", surface.get_size(), raw))
    # One palette for every frame, so the still stage compresses to almost nothing,
    # taken from frames across the whole clip so it has every lane's colours.
    w, h = surface.get_size()
    picks = shots[:: max(1, len(shots) // 8)]
    montage = Image.new("RGB", (w, h * len(picks)))
    for i, shot in enumerate(picks):
        montage.paste(shot, (0, h * i))
    palette = montage.quantize(255, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    frames = [shot.quantize(palette=palette, dither=Image.Dither.NONE) for shot in shots]
    frames[0].save(
        path, save_all=True, append_images=frames[1:], duration=1000 // fps, loop=0, optimize=True
    )
    print("wrote", path, f"{path.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    raise SystemExit(main())
