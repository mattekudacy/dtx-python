"""Opening the game window, windowed or fullscreen."""

from __future__ import annotations

import contextlib

import pygame

from drumgame.config import MIN_HEIGHT, MIN_WIDTH


def open_display(width: int, height: int, fullscreen: bool) -> pygame.Surface:
    """(Re)create the display surface. Fullscreen uses the desktop resolution;
    the UI scales itself to whatever size comes back."""
    if fullscreen:
        return pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    screen = pygame.display.set_mode((width, height), pygame.RESIZABLE)
    # stop the window being dragged too small to read
    with contextlib.suppress(AttributeError, pygame.error):
        pygame.Window.from_display_module().minimum_size = (MIN_WIDTH, MIN_HEIGHT)
    return screen


def current_surface() -> pygame.Surface:
    """The window's surface; there is always one once the display is open."""
    surface = pygame.display.get_surface()
    if surface is None:
        raise RuntimeError("the display is not open")
    return surface
