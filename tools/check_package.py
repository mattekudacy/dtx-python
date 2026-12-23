"""Check that an installed drumgame has the data files it needs.

Run it with the Python of the environment drumgame is installed in, from a
folder that is not the source tree, so the installed copy is what is checked.
"""

import sys
from importlib import resources

REQUIRED = [
    "data/default.toml",
    "data/fonts/BarlowSemiCondensed-Bold.ttf",
    "data/fonts/Kanit-BlackItalic.ttf",
    "assets/mascot.webp",
    "assets/music/beyond_the_high_score.mp3",
    "assets/music/ready_for_the_next_run.mp3",
    "assets/voice/drumfreaks.mp3",
    "assets/voice/stage_clear.mp3",
    "assets/voice/basic.mp3",
    "assets/voice/advanced.mp3",
    "assets/voice/extreme.mp3",
    "assets/voice/master.mp3",
    "assets/svg/crowd.svg",
    "assets/svg/download.svg",
    "assets/svg/emblem.svg",
    "assets/svg/drum.svg",
]


def main() -> int:
    root = resources.files("drumgame")
    missing = [name for name in REQUIRED if not root.joinpath(*name.split("/")).is_file()]
    for name in missing:
        print("missing from the package:", name)
    if missing:
        return 1
    from drumgame.config import load_config

    load_config()  # the bundled defaults parse
    print("package ok:", len(REQUIRED), "files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
