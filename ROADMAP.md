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
- [x] **A4** README with screenshots and a short GIF of play (made by `tools/make_screenshots.py`); an architecture diagram
- [x] **A5** Installable with one command: `uv tool install git+https://github.com/mattekudacy/dtx-python`; CI installs the built wheel on all three systems. PyPI publishing is wired (`publish.yml`, run by hand from the Actions tab) but needs a one-time trusted-publisher setup on pypi.org by the owner
- [x] **A6** Test coverage report in CI (table in the run summary, `coverage.xml` kept), and a floor (`fail_under = 90`, branch coverage, currently about 93%) so it cannot quietly fall
- [ ] **A7** Replay-based timing regression test from a recorded MIDI session (**kit** to record)

## B. Gameplay people will remember

- [x] **B1** Results screen with a timing histogram, per-lane accuracy and a map of where you missed
- [x] **B2** "Practise my weak spots": one key loops the worst bars, using practice mode
- [x] **B3** Speed trainer: loop a section, and the speed rises a step after two clean passes in a row (T in practice, or Training > Speed trainer)
- [x] **B3b** Wait mode: the song stops until you hit the next note
- [x] **B4** Hit sounds for keyboard players (synthesised drum sounds, one per lane), and volumes for music, click and hits
- [x] **B5** In-game settings screen (offset, layout, scroll speed, volumes, key map), reached from M5
- [x] **B6** MIDI learn: hit a pad to assign it (`--learn`)
- [x] **B7** Separate visual and audio offsets in calibration

## M. Menus and look

The feel: a cyberpunk, synthwave look (reference: a neon rhythm-game song-select
screen). Deep violet fading to magenta, a perspective grid floor, cyan and magenta
neon edges with a soft glow, skewed tabs and cards, a heavy italic display face,
a tilted jacket picture in a glowing frame, and a bold yellow START button.
Everything is pygame drawing, pre-rendered and cached per window size so it holds
60 fps; no shaders and nothing native.

Structure: **Main menu** (Play, Training, Setup, Quit) with a status strip (MIDI
connected, current offset). Esc goes back one level.

Build in this order:

- [x] **M1** Theme: neon palette, gradient and perspective-grid background, glow, skewed panels and tabs, italic display font (an open-licence face, bundled like Barlow), shared by every screen in `ui.py`
- [x] **M2** Navigation shell: main menu, Training and Setup pages, a screen stack so Esc backs out, existing screens plugged in, status strip
- [x] **M3** Song select restyle: tilted jacket art in a neon frame, staggered cards with the chosen one pulled out, skewed difficulty tabs, search box and sort (title, artist, BPM, best), CLEAR badge, difficulty stars (from `#DLEVEL` where a chart has one), best-score list, START button
- [x] **M4** Training page: practise a song, weak spots (from the last run), timing test; the speed trainer (B3) and warm-ups (M7) join it as they are built
- [x] **M5** Setup page: calibrate, learn pads, reset saved settings (with a confirm), diagnostics toggle, and the settings screen (B5)
- [x] **M6** Restyle the play, pause and results screens to match, so the game does not change look when a song starts
- [x] **M7** Warm-ups: built-in exercises that need no chart (metronome with pad-by-pad check, single-stroke rolls, paradiddles at a chosen BPM)
- [x] **M8** Menu sounds and motion: move and select sounds (needs the mixer from B4), slide and glow transitions
- [x] **M9** Anime arcade restyle: SVG art kit, stage backdrop, steel panels, glossy buttons, perspective highway
- [x] **M15** Results reveal: panels and bars animate, the score counts up centre stage, the grade is stamped, results music loops
- [x] **M14** Arcade redesign after GITADORA and DTXManiaNX: flat highway with straight-falling bar notes, live-show backdrop, cut-out mascot, drumstick cursor, spoken difficulties, lock-in sound, white song cards, difficulty stack, vertical song map, Kanit display type (replaces the look of M9)
- [x] **M13** Spoken name over the menu music at start-up (the music ducks under it), STAGE CLEAR window with its voice 1.5 s after the last note, then the score
- [x] **M12** Song details screen between the list and the game: jacket, title, difficulty, best score, GET READY bar, fade into play
- [x] **M11** Renamed to DrumFreaks on screen (command and folders unchanged), menu background music with a half-second delay and preview hand-off, a punchier "locked in" select sound
- [x] **M10** Mouse everywhere with a drumstick cursor and fairy-dust trail, F1 to hide key hints, a mascot picture on the main menu, and importing songs from a zip (Setup > Import songs, drag and drop, `--import`)

Order of work: M1, M2, M3, then B5 (settings), then B3 and M7 (speed trainer and
warm-ups into Training), M4 and M5 filled in as their parts exist, M6, M8.

## C. Kit-specific

- [ ] **C1** Cross-lane crosstalk filter (the floor tom firing the ride) (**kit**)
- [ ] **C2** Dynamics scoring: judge ghost notes and accents from MIDI velocity (**kit**)
- [ ] **C3** Hi-hat pedal position (CC) for open and closed (**kit**)
- [ ] **C4** Loopback test that separates audio delay from input delay (**kit**)
- [ ] **C5** Cymbal chokes: grabbing a cymbal cuts its sound short; charts can ask for one (**kit**)

## D. Big swings

- [x] **D1** Chart recorder: play along and save the performance as a chart
- [x] **D2** Replays and ghost runs
- [x] **D3** Export to MIDI and DTX
- [x] **D4** Tempo and beat detection for audio with no chart
- [x] **D5** Chart editor
- [x] **D6** Make a video of a run: the lanes, notes and score on a transparent or black background, to lay over your own footage

## E. Practice

- [ ] **E1** Offer the suggested offset on the results screen: when a run is consistently early or late, one key applies the correction
- [ ] **E2** More drills, grouped (rudiments, grooves, fills, kick patterns), well beyond the current seven warm-ups
- [ ] **E3** Today's practice: a short set picked from your weak spots and the drills, played one after another

## F. Playing without a screen in front of you

- [ ] **F1** Tablet view: open an address in a tablet's browser and see the lanes there; the computer keeps the sound, MIDI and scoring (**kit**)
- [ ] **F2** Android app: play with only a tablet and a kit. Decide after F1; the one goal that could justify Rust

## G. What DTXManiaNX has

- [ ] **G1** Separate open and closed hi-hat notes, kept from the chart instead of merged
- [ ] **G2** Separate left and right bass drum notes, for double-pedal charts
- [ ] **G3** Minimum hit strength per pad, so light accidental hits are ignored (**kit**)
- [ ] **G4** Auto-play for chosen pads, to learn one limb at a time
- [ ] **G5** Play the rest of a chart's own samples: short effect sounds and later backing chips (the backing track, long extra tracks and drum sounds on a hit already play)
- [ ] **G6** More judgement levels than Perfect and Good
- [ ] **G7** Optional stage failure when the gauge empties
- [ ] **G8** Hidden, sudden and random note options
- [ ] **G9** Skill points across all songs
- [ ] **G10** Skins
- [ ] **G11** Editor: add tempo changes and time signatures, and copy bars

## H. Worth taking from DTXManiaST

- [ ] **H1** Run every menu from the pads, ignoring hits for a moment after a screen changes (**kit**)
- [ ] **H2** Keep every hit from every run, so weak spots come from all your plays, not just the last one
- [ ] **H3** More practice modes: build up (one bar, then longer), fills only, section changes, and watch then play
- [ ] **H4** A quick offset per song, for charts whose music is slightly off, without saving an edited copy as the chart editor does
- [ ] **H5** Kit presets beyond the TD-17, with settings kept per device (**kit**)
- [ ] **H6** Progress over time: practice minutes, and how each song has improved
- [ ] **H7** Favourite songs
- [ ] **H8** Warn before a tempo change, with the next BPM and a countdown
- [ ] **H9** Tell the player when a new version is out
- [ ] **H10** Show rim shots and cross-sticks on the notes (**kit**)

Order of work for F to H: H1, H2, G1 (with C3), G3 (may solve part of C1), G4, then F1.

## Notes

- CI runs the tests on Linux, Windows and Intel macOS. The released installers have been tried by hand on Windows and Linux, not on a Mac.
- Keep the project pure Python: no native extensions of our own.
