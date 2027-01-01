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
    # How the button looks: a colour name from art.BUTTON_COLORS, a short
    # tagline and an icon from drumgame/assets/svg. All optional.
    color: str = "steel"
    tagline: str = ""
    icon: str = ""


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
            Item(
                "Play",
                "Pick a song and drum along.",
                action="play",
                color="gold",
                tagline="Select a song and play",
                icon="drum",
            ),
            Item(
                "Training",
                "Practice tools: slow a song down, loop the hard bars, work on your weak spots.",
                page="training",
                color="blue",
                tagline="Speed, loops and timing drills",
                icon="pads",
            ),
            Item(
                "Get songs",
                "Download charts from the Furukon repository (dtx.furukon.com).",
                action="download",
                color="green",
                tagline="Download new songs",
                icon="download",
            ),
            Item(
                "Setup",
                "Calibrate your timing and teach the game which pad is which.",
                page="setup",
                color="orange",
                tagline="Calibrate, pads and options",
                icon="gear",
            ),
            Item(
                "Quit",
                "Close the game.",
                action="quit",
                color="red",
                tagline="Return to the desktop",
                icon="power",
            ),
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
                color="green",
            ),
            Item(
                "Speed trainer",
                "Pick a song, mark a loop with 1 and 2, and play it slow. After two clean passes "
                "in a row the tempo climbs a step, until you reach full speed.",
                action="trainer",
                color="blue",
            ),
            Item(
                "Wait mode",
                "Pick a song and learn it at your own pace: if you miss your moment, the song "
                "stops on that note until you play it. H switches it on and off in any song.",
                action="wait",
                color="green",
            ),
            Item(
                "Watch best run",
                "Pick a song and watch your highest-scoring run of it played back. While you "
                "play that song, the score shows how far ahead or behind that run you are.",
                action="watch",
                color="blue",
            ),
            Item(
                "Weak spots",
                "Loop the bars you missed most in your last full run, slowed down if you like. "
                "Play a song through first so there is a run to look at.",
                action="weakspots",
                color="purple",
            ),
            Item(
                "Timing test",
                "Steady quarter notes on the snare for 16 bars. The results screen shows how "
                "early or late you land on average and how even you are.",
                action="timingtest",
                color="orange",
            ),
            Item(
                "Today's practice",
                "Three drills picked for the drums you have been missing, different each day, "
                "then the weak bars of the last song you played.",
                action="today",
                color="green",
            ),
            Item(
                "Warm-ups",
                "Rudiments, grooves, fills, kick patterns and a pad-by-pad check at a tempo you "
                "choose, marked with the hand for each note. No chart needed.",
                action="warmups",
                color="gold",
            ),
            Item(
                "Progress",
                "How long you have practised, day by day, and how your accuracy has moved "
                "on each song.",
                action="progress",
                color="purple",
            ),
        ),
    ),
    "setup": Page(
        "setup",
        "Setup",
        (
            Item(
                "Import songs",
                "Add songs from a zip file. Zips in your Downloads folder are listed; "
                "you can also drag one onto the window. Charts go in your songs folder.",
                action="import",
                color="green",
            ),
            Item(
                "Record a chart",
                "Set a tempo and play: what you hit is saved as a chart in your songs folder, "
                "ready to play back.",
                action="record",
                color="gold",
            ),
            Item(
                "Edit a chart",
                "Choose a song to add or remove notes, or to fix its tempo and timing. "
                "Saved as a copy; the original is left alone.",
                action="edit",
                color="green",
            ),
            Item(
                "Calibrate latency",
                "Hit along to a click for about 25 seconds. The game measures how far your hits "
                "land from the sound and corrects for it. Do it with the kit.",
                action="calibrate",
                color="blue",
            ),
            Item(
                "Learn my pads",
                "Hit each pad when asked and the game records which MIDI note it sends. "
                "Use it if a pad plays the wrong lane.",
                action="learn",
                color="purple",
            ),
            Item(
                "Settings",
                "Audio offset, scroll speed, lane layout, reduced motion and the keyboard keys, "
                "without editing a file.",
                action="settings",
                color="orange",
            ),
            Item(
                "Reset saved settings",
                "Forget the learned pad map and the calibration. Your config file is not touched.",
                action="reset",
                color="red",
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
