"""Chart reductions: lane collapse for smaller layouts, ghost-note removal."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from drumgame.chart.model import Note
from drumgame.lanes import Layout


def collapse_lanes(notes: Iterable[Note], layout: Layout) -> list[Note]:
    """Fold notes into the layout's lanes, merging any that now coincide.

    When a ghost and a full note merge, the full note wins. A hand marked on
    either is kept, the winner's first.
    """
    merged: dict[tuple[int, str], Note] = {}
    for n in notes:
        lane = layout.resolve(n.lane)
        if lane is None:
            continue
        key = (n.tick, lane)
        prev = merged.get(key)
        if prev is None or (prev.ghost and not n.ghost):
            hand = n.hand or (prev.hand if prev else "")
            merged[key] = replace(n, lane=lane, hand=hand)
        elif n.hand and not prev.hand:
            merged[key] = replace(prev, hand=n.hand)
    return sorted(merged.values(), key=lambda n: n.tick)


def drop_ghosts(notes: Iterable[Note]) -> list[Note]:
    return [n for n in notes if not n.ghost]
