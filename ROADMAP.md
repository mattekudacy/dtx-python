# Roadmap

Work through this one item at a time: pick the next unchecked item, build it with
tests, tick it off here. IDs are stable, so "do B2" always means the same thing.

`[x]` done  ·  `[ ]` to do  ·  **kit** = needs the e-drum kit to test properly

## Done

- [x] Play screen, judging, scoring, gauge, MIDI and keyboard input, TD-17 map checked
- [x] Latency calibration (`--calibrate`)
- [x] Song clock on the sound card's sample counter; click and backing audio in one buffer
- [x] DTX import (channel table checked against DTXMania's source), with banner
- [x] Practice mode: slow down without changing pitch, loop bars
- [x] Guitar Pro 3-5 import
- [x] Song menu with banner, preview clip, difficulties, best scores

## A. Engineering quality

- [x] **A1** CI: tests on Linux, macOS and Windows for every push and pull request
- [x] **A2** Lint and format with ruff, a type check, both in CI
- [x] **A3** Diagnostics overlay (F3): frame time, audio callback jitter, clock error, input delay
- [ ] **A4** README with screenshots and a short GIF of play; an architecture diagram
- [ ] **A5** Installable with one command (`uv tool install`), then PyPI
- [ ] **A6** Test coverage report in CI, and a floor so it cannot quietly fall
- [ ] **A7** Replay-based timing regression test from a recorded MIDI session (**kit** to record)

## B. Gameplay people will remember

- [x] **B1** Results screen with a timing histogram, per-lane accuracy and a map of where you missed
- [ ] **B2** "Practise my weak spots": one key loops the worst bars, using practice mode
- [ ] **B3** Speed trainer (speed rises after clean loop passes) and a wait mode
- [ ] **B4** Hit sounds for keyboard players, and a volume mixer (music, click, hits)
- [ ] **B5** In-game settings screen (offset, layout, scroll speed, volumes, key map)
- [x] **B6** MIDI learn: hit a pad to assign it (`--learn`)
- [ ] **B7** Separate visual and audio offsets in calibration

## C. Kit-specific

- [ ] **C1** Cross-lane crosstalk filter (the floor tom firing the ride) (**kit**)
- [ ] **C2** Dynamics scoring: judge ghost notes and accents from MIDI velocity (**kit**)
- [ ] **C3** Hi-hat pedal position (CC) for open and closed (**kit**)
- [ ] **C4** Loopback test that separates audio delay from input delay (**kit**)

## D. Big swings

- [ ] **D1** Chart recorder: play along and save the performance as a chart
- [ ] **D2** Replays and ghost runs
- [ ] **D3** Export to MIDI and DTX
- [ ] **D4** Tempo and beat detection for audio with no chart
- [ ] **D5** Chart editor

## Notes

- Only Arch Linux has been tested so far. A1 will say what breaks elsewhere.
- Keep the project pure Python: no native extensions of our own.
