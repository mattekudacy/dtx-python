"""Today's practice: three drills, aimed at the drums you have been missing."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from drumgame.chart.warmups import EXERCISES, Exercise

WEAK_SHARE = 0.1  # a drum missed less often than this needs no extra work
MIN_ASKED = 8  # nor does one that has hardly come up
TARGETS = 2  # drills aimed at weak drums

# the group whose drills work on a drum (only the pad check plays the left crash)
GROUP_FOR = {
    "snare": "Rudiments",
    "kick": "Kick patterns",
    "hh_pedal": "Grooves",
    "hihat": "Grooves",
    "ride": "Grooves",
    "tom_hi": "Fills",
    "tom_mid": "Fills",
    "tom_floor": "Fills",
    "crash_r": "Fills",
}


@dataclass(frozen=True)
class Plan:
    names: tuple[str, ...]  # in the order to play them
    bpm: int
    weak: tuple[str, ...]  # the drums the drills were picked for, the worst first


def lanes_of(ex: Exercise) -> set[str]:
    return {lane for lane, _ in ex.rows + ex.fill}


def plan(misses: Mapping[str, tuple[int, int]], day: int) -> Plan:
    """A rudiment to warm up on, then drills for the drums in `misses` (lane ->
    asked, missed) with the largest share missed. `day` turns the choice over, so
    that tomorrow's is different. The tempo is the slowest of their own."""
    weak = sorted(
        (
            lane
            for lane, (asked, missed) in misses.items()
            if lane in GROUP_FOR and asked >= MIN_ASKED and missed >= asked * WEAK_SHARE
        ),
        key=lambda lane: (-misses[lane][1] / misses[lane][0], lane),
    )
    chosen: list[Exercise] = []

    def add(group: str, lane: str | None = None, turn: int = 0) -> None:
        options = [
            e
            for e in EXERCISES
            if e.group == group and e not in chosen and (lane is None or lane in lanes_of(e))
        ]
        if options:
            chosen.append(options[(day + turn) % len(options)])

    add("Rudiments")
    aimed: list[str] = []
    for lane in weak:
        if len(chosen) > TARGETS:
            break
        before = len(chosen)
        if any(lane in lanes_of(e) for e in chosen[1:]):
            aimed.append(lane)  # already covered
            continue
        add(GROUP_FOR[lane], lane)
        if len(chosen) > before:
            aimed.append(lane)
    for turn, group in enumerate(("Grooves", "Fills")):
        if len(chosen) <= TARGETS:
            add(group, turn=turn)
    return Plan(tuple(e.name for e in chosen), min(e.bpm for e in chosen), tuple(aimed))
