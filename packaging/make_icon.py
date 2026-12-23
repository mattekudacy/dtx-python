"""Render the game's emblem to a square PNG for the app icons."""

import sys
from pathlib import Path

import pygame

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    size = int(sys.argv[2])
    icon = pygame.image.load_sized_svg(ROOT / "drumgame/assets/svg/emblem.svg", (size, size))
    pygame.image.save(icon, sys.argv[1])


if __name__ == "__main__":
    main()
