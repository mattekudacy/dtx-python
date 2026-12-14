"""Rasterise SVG art at the exact pixel size it is drawn at, and remember it.

The art kit is SVG (see drumgame/assets/svg/ and art.py), so it stays crisp at
any window size. pygame-ce's renderer (nanosvg) handles paths, basic shapes,
strokes, opacity and gradients with gradientUnits="userSpaceOnUse"; it has no
filters, masks, clip paths or text, so the art avoids them.

Rasterising is slow (milliseconds), so every result is cached by the SVG text
and the size: a window resize rasterises each piece once, and a frame is only
blits. This module depends on nothing else in the game.
"""

from __future__ import annotations

import hashlib
import io
from collections import OrderedDict
from importlib import resources

import pygame

ASSET_PACKAGE = "drumgame"
ASSET_DIR = "assets/svg"
CACHE_LIMIT = 600  # rasterised surfaces kept; the oldest go first

_cache: OrderedDict[tuple, pygame.Surface] = OrderedDict()
_files: dict[str, str] = {}
stats = {"rasterised": 0, "hits": 0}  # for tests and profiling


def clear() -> None:
    """Forget every rasterised surface (file texts stay)."""
    _cache.clear()


def _key(svg_text: str, size: tuple[int, int]) -> tuple:
    digest = hashlib.blake2b(svg_text.encode(), digest_size=12).digest()
    return (digest, size)


def rasterise(svg_text: str, size: tuple[int, int]) -> pygame.Surface:
    """`svg_text` drawn at `size` pixels, uncached. A failed render (or a pygame
    without SVG support) comes back as a transparent surface, so missing art
    never takes the game down."""
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    try:
        surf = pygame.image.load_sized_svg(io.BytesIO(svg_text.encode()), (w, h))
    except (pygame.error, AttributeError, ValueError, OSError):
        return pygame.Surface((w, h), pygame.SRCALPHA)
    if surf.get_size() != (w, h):  # the renderer keeps the aspect ratio; stretch to fit
        surf = pygame.transform.smoothscale(surf.convert_alpha(), (w, h))
    if pygame.display.get_surface() is not None:
        surf = surf.convert_alpha()
    return surf


def render(svg_text: str, size: tuple[int, int]) -> pygame.Surface:
    """`svg_text` rasterised at `size`, from the cache when it was drawn before.
    The surface is shared: do not draw on it (copy it first)."""
    size = (max(1, int(size[0])), max(1, int(size[1])))
    key = _key(svg_text, size)
    surf = _cache.get(key)
    if surf is not None:
        stats["hits"] += 1
        _cache.move_to_end(key)
        return surf
    surf = rasterise(svg_text, size)
    stats["rasterised"] += 1
    _cache[key] = surf
    while len(_cache) > CACHE_LIMIT:
        _cache.popitem(last=False)
    return surf


def text_of(name: str) -> str:
    """The SVG source of an asset file, by name without the extension."""
    if name not in _files:
        path = resources.files(ASSET_PACKAGE).joinpath(ASSET_DIR, f"{name}.svg")
        _files[name] = path.read_text(encoding="utf-8")
    return _files[name]


def recolor(svg_text: str, colors: dict[str, str]) -> str:
    """Swap key colours for real ones. Asset files paint parts that take a
    colour (a lane's, a button's) in placeholder colours such as #ff00ff, so
    one file serves every variant and still opens in an SVG editor."""
    for old, new in colors.items():
        svg_text = svg_text.replace(old, new).replace(old.upper(), new)
    return svg_text


def load(name: str, size: tuple[int, int], colors: dict[str, str] | None = None) -> pygame.Surface:
    """The asset file `name` rasterised at `size`, with key colours swapped."""
    source = text_of(name)
    return render(recolor(source, colors) if colors else source, size)


def viewbox(svg_text: str) -> tuple[float, float]:
    """The width and height of an SVG's viewBox, for keeping its aspect ratio."""
    start = svg_text.find('viewBox="')
    if start < 0:
        raise ValueError("no viewBox")
    parts = svg_text[start + 9 : svg_text.find('"', start + 9)].replace(",", " ").split()
    return float(parts[2]), float(parts[3])
