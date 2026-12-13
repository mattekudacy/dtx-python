"""The menu pages and where you are in them. No pygame in here.

An item either opens another page or names an action for the caller to carry
out. Items that are planned but not built are listed as disabled, so the menu
shows where the game is going.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    label: str
    hint: str  # a sentence or two, shown beside the list
    action: str | None = None  # what the caller should do
    page: str | None = None  # or a page to open
    enabled: bool = True


@dataclass(frozen=True)
class Page:
    id: str
    title: str
    items: tuple[Item, ...]

    def first_enabled(self) -> int:
        return next((i for i, item in enumerate(self.items) if item.enabled), 0)


PAGES: dict[str, Page] = {
    "main": Page(
        "main",
        "Main menu",
        (
            Item("Play", "Pick a song and drum along.", action="play"),
            Item(
                "Training",
                "Practice tools: slow a song down, loop the hard bars, work on your weak spots.",
                page="training",
            ),
            Item(
                "Setup",
                "Calibrate your timing and teach the game which pad is which.",
                page="setup",
            ),
            Item("Quit", "Close the game.", action="quit"),
        ),
    ),
    "training": Page(
        "training",
        "Training",
        (
            Item(
                "Practise a song",
                "Pick a song and start paused with the practice keys on screen. "
                "[ and ] set the speed, 1 and 2 mark a loop, 3 clears it, "
                "and W loops your weakest bars after a full run.",
                action="practise",
            ),
            Item(
                "Speed trainer",
                "Pick a song, mark a loop with 1 and 2, and play it slow. After two clean passes "
                "in a row the tempo climbs a step, until you reach full speed.",
                action="trainer",
            ),
            Item(
                "Weak spots",
                "Loop the bars you missed most in your last full run, slowed down if you like. "
                "Play a song through first so there is a run to look at.",
                action="weakspots",
            ),
            Item(
                "Timing test",
                "Steady quarter notes on the snare for 16 bars. The results screen shows how "
                "early or late you land on average and how even you are.",
                action="timingtest",
            ),
            Item(
                "Warm-ups",
                "Rolls, paradiddles, triplets and a pad-by-pad check at a tempo you choose. "
                "No chart needed.",
                action="warmups",
            ),
        ),
    ),
    "setup": Page(
        "setup",
        "Setup",
        (
            Item(
                "Calibrate latency",
                "Hit along to a click for about 25 seconds. The game measures how far your hits "
                "land from the sound and corrects for it. Do it with the kit.",
                action="calibrate",
            ),
            Item(
                "Learn my pads",
                "Hit each pad when asked and the game records which MIDI note it sends. "
                "Use it if a pad plays the wrong lane.",
                action="learn",
            ),
            Item(
                "Settings",
                "Audio offset, scroll speed, lane layout, reduced motion and the keyboard keys, "
                "without editing a file.",
                action="settings",
            ),
            Item(
                "Reset saved settings",
                "Forget the learned pad map and the calibration. Your config file is not touched.",
                action="reset",
            ),
        ),
    ),
}
ROOT = "main"


class Navigator:
    """A stack of pages. The bottom is the main menu."""

    def __init__(self, pages: dict[str, Page] | None = None, start: str = ROOT) -> None:
        self.pages = pages or PAGES
        if start not in self.pages:
            raise KeyError(start)
        self._stack = [start]

    @property
    def page(self) -> Page:
        return self.pages[self._stack[-1]]

    @property
    def depth(self) -> int:
        return len(self._stack)

    def open(self, page_id: str) -> None:
        if page_id not in self.pages:
            raise KeyError(page_id)
        self._stack.append(page_id)

    def back(self) -> bool:
        """Go up one page. False (and no change) when already at the main menu."""
        if len(self._stack) == 1:
            return False
        self._stack.pop()
        return True
