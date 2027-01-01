# DrumFreaks

**The easiest way to get the game is the [DrumFreaks website](https://mattekudacy.github.io/drumfreaks/).**

(The command, the Python package and the config folders are still called `drumgame`.)

A DTXMania-style rhythm game for electronic drums, in Python. Notes fall down
one lane per pad; you hit the pads in time. Input is MIDI (built around a
Roland TD-17), with the computer keyboard as a full fallback so it is playable
with no kit. Pure Python: pygame for the screen, miniaudio for sound, numpy for
the maths.

![Playing the built-in rock beat](docs/img/play.gif)

| | |
|---|---|
| ![Song selection](docs/img/songs.png) | ![Results](docs/img/results.png) |
| Song select: jacket art, the difficulty stack with levels, CLEAR flags, best scores, search and sort tabs | Results: grade cymbal, score, tally, timing histogram, each drum with its icon, where you missed |
| ![Main menu](docs/img/menu.png) | ![Training](docs/img/training.png) |
| The main menu | Training: practise, speed trainer, weak spots, warm-ups |
| ![Paused](docs/img/pause.png) | ![Settings](docs/img/settings.png) |
| Paused, with every practice key | Settings, with help for the chosen row |

(The pictures are made by `tools/make_screenshots.py` from invented songs, so no
copyrighted charts are in the repository.)

**What it does**

- Plays DTXMania `.dtx` charts (with `set.def` packs and backing tracks), MIDI
  files, Guitar Pro 3-5 files, and its own JSON charts.
- Judges your hits against a song clock locked to the sound card's sample
  counter, so the music and the judging cannot drift apart over a long song.
- Calibrates latency from your own hits, and learns which MIDI note each pad sends.
- Downloads songs from inside the game: search the
  [Furukon Simfiles Repository](https://dtx.furukon.com/), hear a preview, press
  Enter, play.
- Practice tools: slow a song down (time-stretched, not just slowed), loop bars,
  a speed trainer that climbs as you play cleanly, weak-spot practice from your
  last run, and chart-free drills (rudiments, grooves, fills, kick
  patterns) marked with the hand for each note.
- A results screen that shows how early or late you play, per drum and per bar.
- Hit sounds for keyboard players, volumes, a settings screen, and a diagnostics
  overlay (`F3`) that shows frame times, input delay and clock error.
- A live-show look: stage lights fan out behind the drummer over a cheering
  crowd, drawn like a pop-art poster in cobalt, orange and yellow, with white
  song cards and heavy italic type. Notes fall straight down a flat highway
  onto a yellow line, with footprints on the pedal notes and cymbal shapes on the
  cymbal notes, all rocking to the beat, and the kit glowing underneath. A hit
  bursts into light in its lane's colour. `reduce_motion` keeps it all still.

Not built yet: see [ROADMAP.md](ROADMAP.md).

## Install

**Installers** for Windows, macOS and Linux are on the
[releases page](https://github.com/mattekudacy/dtx-python/releases/latest); they need
no Python. They are not signed yet, so the first start needs one extra step:

- **Windows:** on "Windows protected your PC", choose *More info*, then *Run anyway*.
- **macOS:** drag DrumFreaks to Applications and open it. When macOS blocks it, go to
  System Settings > Privacy & Security and choose *Open Anyway*.
- **Linux:** make the AppImage executable (`chmod +x DrumFreaks-linux-x86_64.AppImage`).

The installed game keeps songs in a `DrumFreaks/songs` folder in your home folder.
Song videos still need FFmpeg on your system.

**With uv**, which also gives you the `drumgame` command: you need [uv](https://docs.astral.sh/uv/) (one line to install it, see their site).
Then one command installs the game and puts `drumgame` on your path:

```bash
uv tool install git+https://github.com/mattekudacy/dtx-python
drumgame
```

Update later with `uv tool upgrade drumgame`; remove it with `uv tool uninstall drumgame`.
To try it without installing: `uvx --from git+https://github.com/mattekudacy/dtx-python drumgame`.
It needs Python 3.11 or newer (uv fetches one if you have none). On Linux you also
need the ALSA runtime (`alsa-lib` on Arch, `libasound2` on Debian and Ubuntu); the
MIDI library is built from source if there is no ready-made wheel, which also needs
the headers (`libasound2-dev`) and a compiler. Songs go in a `songs/` folder next to
where you run it, or anywhere with `--songs DIR` (or import a zip from the menu).
`drumgame --version` shows what is installed.

CI builds the package and installs it into a clean environment on Linux, macOS and
Windows on every change, so the installed game has its fonts, art and music.

## Setup from source (Arch Linux)

```bash
sudo pacman -S base-devel pkgconf alsa-lib alsa-utils python
```

```bash
python -m venv .venv && source .venv/bin/activate
```

```bash
pip install -e ".[dev]"
```

`python-rtmidi` compiles against ALSA; if its build fails, `alsa-lib` or
`base-devel` is usually what is missing. It is a required dependency, so the
install fails until it builds. If MIDI is unavailable when the game starts, it
falls back to the keyboard.

## Running

```bash
drumgame                      # the title screen and main menu (see below)
drumgame songs/song.mid       # import a MIDI file and play its drum part
drumgame songs/chart.json     # play a chart in the internal format
drumgame songs/song.dtx       # import a DTXMania chart and play it, with its backing track
drumgame songs/song.gp5       # import the drum track of a Guitar Pro 3-5 file
drumgame --layout compact     # 6 lanes instead of 10
drumgame --fullscreen         # or press F11 while playing
drumgame --ui-scale 1.2       # bigger text and notes, for reading from the kit
drumgame song.mid --save-chart songs/song.json   # convert, do not play
```

Default keys, left to right: `Q` left crash, `S` hi-hat, `Z` hi-hat pedal,
`D` snare, `F` high tom, `Space` kick, `J` mid tom, `K` floor tom, `L` right
crash, `;` ride. `Esc` or `Enter` pauses, `Esc` again quits, `Backspace`
restarts, `F11` switches fullscreen, `F3` shows the diagnostics overlay.

The window can be resized and the whole screen scales to fit it. The gauge
along the foot of the highway fills on hits and drains on misses; it is a
display of recent form, and the song always plays to the end.

On screen, left to right: the score column (score, accuracy, best combo, the
judgement counts and the timing meter), the highway, the song map, and the song
itself. Judgements pop up in the lane you hit (with EARLY or LATE on a "good")
and fold away again, and the combo counter sits behind the notes. The song map
stands on end, start at the bottom: longer rows are busier moments, and the
ticks are section starts. The timing meter shows your recent hits on an
early-to-late scale with their average, which is the number to watch when
calibrating.

Keyboard hits are timestamped once per frame, so they are less precise than
MIDI hits, which are stamped on arrival in the rtmidi callback thread. Do not
tune hit windows from keyboard play.

## MIDI

```bash
drumgame --list-ports         # the kit should be listed
drumgame --monitor            # print every hit: channel, note, lane, status
drumgame --port TD-17         # pick a port by name substring
drumgame --learn              # record which notes each pad sends
drumgame --calibrate          # measure and save your audio offset
```

TD-17 settings: USB driver mode **GENERIC**, MIDI Tx/Rx **ON**, connected
directly rather than through a hub. If the port does not show up, check those
first, then `amidi -l` and `aseqdump -l`.

The built-in TD-17 note map has been checked against a real TD-17 with
`--monitor`. If your kit is set up differently, run `--monitor`, hit every pad
and zone, and fix any line that says `unmapped` or shows the wrong lane by
overriding it in your config.

If a pad plays the wrong lane, `drumgame --learn` asks for each pad in turn and
records the notes it sends, replacing the built-in map (soft notes are ignored,
so crosstalk stays out). Learn mode and calibration save to
`~/.config/drumgame/saved.json`, which takes precedence over `config.toml`;
`drumgame --reset-saved` removes it.

To exercise the MIDI path with no kit, run the game with a virtual port and
send it a beat:

```bash
drumgame --virtual-port
```

```bash
python tools/send_test_notes.py --port drumgame
```

## The menus

`drumgame` with no chart opens the title screen: a count-in on the sticks, then the
name lands with a crash as a voice says it. Any key, click or pad hit goes on to the
main menu; during the entrance, the first one skips to the landing. It is shown once
per run, and `reduce_motion` makes it a still picture.

![Title screen](docs/img/title.png)

In the main menu Up and Down choose, Enter opens, Esc goes back (and quits from the main menu).

**The mouse works everywhere.** The cursor is a drumstick: its tip
points, it strikes when you click, and it sheds fairy dust as it moves (the
dust is off with `reduce_motion`). Hover chooses, click opens, the wheel
scrolls, right-click goes back. In a song, right-click pauses.

**The controls are hidden until you press F1**, on every screen, and F1 hides
them again; the choice is remembered. While they show, each one is a button:
click "Esc back" and it presses Esc. The pause menu, Learn my pads and
Calibrate always show theirs.

**Voices.** On the title screen a voice says the game's name as the logo lands,
and the music comes in under it. When a song ends, a
second and a half after the last note, a STAGE CLEAR window opens with its own
voice (about three seconds; Enter, Space, Esc or a click skips it) and then the
results screen shows the score. The clips are in `drumgame/assets/voice/`; the
volume follows the music volume.

In the song list, changing difficulty says its name: Basic, Advanced, Extreme or
Master. Other names charts use go to the nearest one (Easy and Novice are Basic,
Normal and Regular are Advanced, Hard and Expert are Extreme), and a name the
game does not know goes by its place in the song. Choosing a song plays a heavy
lock-in sound that rings out like a hall. The voice plays at full level over the music, which is not turned down for it;
setting the menu sound volume to 0 silences both sounds. The lock-in sound follows
that volume.

![Stage clear](docs/img/stageclear.png)

**Menu music.** A track (`drumgame/assets/music/beyond_the_high_score.mp3`) loops
behind the menus at 60% of the music volume. It comes in half a second after the
menus go quiet, for example when you come back from a song. When you rest on a
song with a preview clip, the clip replaces it after half a second and plays
instead; songs without a preview leave the track playing. Choosing something
makes a short latch-click, thump and bright ring, so a choice feels locked in.

The picture on the title screen and the main menu is `drumgame/assets/mascot.webp`. To use your own,
save a picture with a transparent background as `mascot.png` in your config folder
(`~/.config/drumgame/`) and it replaces the bundled one.

| Page | Holds |
|---|---|
| Play | the song list, below |
| Training | **Practise a song** (the song list, but each song opens paused on the screen that lists the practice keys); speed trainer and warm-ups are listed as coming soon |
| Setup | **Import songs**, **Calibrate latency**, **Learn my pads**, **Settings**, **Reset saved settings** (asks first) |

### Getting songs

**Get songs** on the main menu lists the charts shared on the
[Furukon Simfiles Repository](https://dtx.furukon.com/), newest first. Type to
search by title, artist or number, press **Tab** to sort (newest, title, artist,
or level by the hardest chart), jump with **Page Up**, **Page Down**, **Home**
and **End** or the mouse wheel and slider, and rest on a song to see its cover, size and
difficulties and to hear its preview, and press **Enter** to download it into
your songs folder. **Esc** cancels a download. Some songs are several hundred MB.

The charts are made by fans, and many come with songs that belong to their
artists, so download only what you have the right to use; the game says so before
the first download. Nothing from the repository is included with this project.
The game is not run by or affiliated with the site, and if the site changes how
it publishes its list or files, this screen can stop working until it is updated.

A song that comes with a video offers two downloads, **With video** and **No
video**, each with its size (**Left** and **Right** choose). The video is often
most of the file.

It connects to the site (covers, previews), to Google Sheets (the song list) and
to Google Drive (the song itself), only while you are on that screen. A copy of
the list and a note of what you downloaded are kept next to your scores, in
`~/.local/share/drumgame/`.

### Importing songs from a zip

Setup > **Import songs** lists the zip files in your Downloads folder that hold
DTX charts (newest first); choose one with Enter or a click. You can also drag a
zip onto the window. It is unpacked into your songs folder (a zip with one folder
keeps that folder's name; loose files go in a folder named after the zip) and
shows up in the song list straight away. Nothing already there is overwritten,
and a zip that tries to write outside the songs folder is refused. From a
terminal: `drumgame --import ~/Downloads/pack.zip` (repeat it for more zips).

A strip along the bottom shows whether a MIDI device is connected and your timing
offset, or tells you to calibrate if you never have. Calibrating or learning pads
inside the menu takes effect straight away; the command-line flags
(`--calibrate`, `--learn`) still work as before.

### Drum sounds

Many DTX charts come with their own drum samples. Keyboard hits play them: each
hit takes the sample of the nearest note in that lane, so open hi-hats and
second snares land where the chart puts them. **Settings > Drum sounds** switches
back to the built-in kit. Pads stay silent unless **Hit sounds** is **Always**,
since an e-kit makes its own sound. The old `.xa` samples in some packs cannot be
decoded and fall back to the built-in kit.

The stage is cleared when the backing song ends, not at the last note.

### Song videos

A chart with a video plays it on the stage: behind the lanes (the default), or
in a window beside them. **Settings > Song video** picks Background, Window or
Off, and **Video brightness** dims it behind the lanes. Videos need
[FFmpeg](https://ffmpeg.org/): install it with your system's package manager, or
install the `video` extra (`imageio-ffmpeg`). Without it, songs play as usual.

### Before a song starts

Choosing a song opens a details screen: the jacket, the title, artist and BPM, the
difficulty with its level and stars, and your best score (medal, score, accuracy,
max combo), with a GET READY bar. After three seconds it fades into the game; Enter
or a click starts at once, Esc or right-click goes back to the list.

![Song details](docs/img/intro.png)

### The song list

`drumgame` with no chart opens a menu of everything under `songs/` (or the folder
given with `--songs DIR`), with the built-in rock beat always at the top. The
chosen song's jacket stands on the left with its BPM and your best score, and
its difficulties stacked below, hardest on top. On the right is the list on
white cards; the chosen one slides out in an orange frame, and START is Enter.

| Key | Does |
|---|---|
| Up, Down | choose a song (Page Up and Page Down jump six, Home and End the ends) |
| Left, Right | choose its difficulty (the stack under the jacket) |
| letters | search titles and artists; every word you type must match |
| Backspace | delete a letter of the search |
| Tab | change the sort: title, artist, BPM, or best score |
| Enter | play |
| F11 | fullscreen |
| Esc | clear the search, and with none, go back to the main menu |

Each card shows the level of the difficulty you have chosen for that song. The
details screen before a song adds up to ten stars,
read from the chart's `#DLEVEL`, which runs 0 to 100: 54 shows five stars,
and halves round up, so 25 shows three. A green CLEAR flag marks a song you
have finished on any difficulty. Charts with no `#DLEVEL` show no stars.

The library is read from the files' headers, so a large collection opens quickly.
A folder with a `set.def` is one song with the difficulties it lists, and shows
the banner, artist and BPM from its charts. Loose `.dtx` files with the same
title share a song; Guitar Pro, MIDI and JSON charts are one song each. A song's
`#PREVIEW` clip plays once you rest on it for a moment. Files the scan cannot
read are warnings on the terminal, never a stop.

Your best score for each chart is kept in `~/.local/share/drumgame/scores.json`
and shown beside the chart. Only an ordinary finished run counts: not one that
was quit early, or used slowed-down or looped practice. When a song ends,
Esc returns to the song list.

## The results screen

When a song ends you get a full-screen breakdown of the run:

The page arrives in motion: the panels fly in and their bars fill, then the score
counts up across the middle of the screen, the grade is stamped beside it, and
both fly home. Enter, Space or a click jumps to the end. "Ready for the Next
Run" loops behind it, at the music volume, until you retry or leave. With
`reduce_motion` the finished page is shown at once.

![The score counting up](docs/img/score.png)

- **How early or late you hit:** a histogram from 100 ms early to 100 ms late,
  with a marker at your average. Yellow bars are perfects, green are goods.
- **Each drum:** the share of its notes you hit, and what went wrong. A drum
  that is consistently early or late (8 ms or more over at least 8 hits) says
  so, for example "14 ms late"; misses and stray hits are listed too.
- **Where you missed:** the song as a strip, one cell per stretch of bars,
  redder where you missed more, and the bars that went worst.

After a practice loop the screen covers only the loop. `Backspace` retries,
`W` loops your weakest spot, `Esc` leaves.

## Diagnostics overlay

`F3` while playing shows what the timing is actually doing, from live
measurements:

| Line | Means |
|---|---|
| frame | how long frames take (average and worst of the last 240) |
| audio buffer | the sound buffer's size and the delay it adds |
| jitter | how far the sound card's requests stray from perfectly even; `late` counts requests that came more than one and a half buffers after the last |
| render uses | how much of each buffer's time the mixing took; near 100% means crackling |
| clock | how far the song clock was from the sound card's before it corrected itself (the first lock-on at the start is left out) |
| input | how long a hit waited between the pad and the game picking it up |

The clock and input lines are the ones to check after changing the buffer size
or the offset.

## Tempo changes

For the last bar before a song speeds up or slows down, a card at the top of the
lanes says which, counts the beats down and shows the new BPM. Changes under
3 BPM, and ones that last under a second, are not announced.

## Stage failure

Off unless you turn it on in **Settings > Stage failure**. With it on, a song
stops with STAGE FAILED when the gauge along the foot of the lanes empties (about
nine misses in a row from the start). `Enter` or the snare tries again, `Esc` or
the left crash leaves. A failed run sets no record. Practice modes, replays and
warm-ups never fail.

## Practice mode

Slow a song down and loop the hard part. Both work while you play:

| Key | Does |
|---|---|
| `[` and `]` | slower and faster, in 5% steps from 50% to 100% |
| `1` | start the loop at the beginning of the bar you are in |
| `2` | end the loop at the end of the bar you are in |
| `3` | clear the loop |
| `W` | loop your weakest spot (see below) |

Press `1` in one bar and `2` in a later one (the same bar is fine) and the song
jumps back to the start of the loop every time it reaches the end. `Backspace`
restarts at the loop instead of the song's start. Only the notes inside the loop
are judged, and the score starts over on each pass. Start at a given speed with `drumgame song.dtx --speed 0.7`.

The song is slowed without changing its pitch (WSOLA, from the pure-Python
`audiotsm`). That takes a few seconds for a whole song, so a speed change waits
about 3 to 15 seconds the first time you use it, then is remembered; the keys
take effect once you stop pressing for under a second. The notes still judge in
song time, so the hit windows are the same size in the music but last longer in
real time. A chart with no backing track slows down instantly.

### Practice modes

`M` in a song steps through four ways of moving the loop for you, then back to
none. It works from the pause screen too. A pass is clean when every note is hit
and nothing extra.

| Mode | What loops |
|---|---|
| Build up | one bar, and a bar more after each clean pass |
| Fills | each fill with the bar before it, moving on when it is clean |
| Section changes | the last bar of one part and the first of the next |
| Watch then play | two bars the game plays, then the same two for you |

Mark a loop with `1` and `2` first to keep the modes inside it. A chart that
names its sections uses those; otherwise fills and changes are found from the
notes, so they are a good guess rather than a promise, and a mode with nothing
to work on is left out.

### Music slightly off on one song

`-` moves a song's music (and video) 5 ms earlier and `=` 5 ms later, with Shift
25 ms, while you play or pause. The game remembers it for that song and leaves
the chart file alone; your own calibration (`audio.offset_ms`) is not touched.

### Practise your weak spots

The results screen picks the stretches you have missed most over your last 20
runs of the song (including practice passes and runs you gave up), and `W` loops
the worst one. A bar missed less than one time in ten is left out. It starts from the bar with the biggest share missed and
grows over neighbouring bars you also missed, up to four bars. Press `W` again,
mid-practice or from the pause screen, for the next worst, then round to the first.
Slow it down with `[` as usual. Practice runs do not set
best scores; clear the loop with `3` and play the whole song to get a fresh report.

The stretch is accurate to about 10 ms from the first bar to the last. (A first
version let WSOLA round its step size, which put the music 0.4 s behind the notes
by the end of a 4-minute song; `drumgame/game/stretch.py` explains the fix.)

### Auto-play some drums

To learn one limb at a time, pause, press `A` and hit the pads (or their keys)
you want the game to play; Enter starts over with them. Their notes are sounded
for you, say AUTO and are not scored, hitting those pads costs nothing, and the other drums
are judged as usual. A run with auto-play sets no best score.

### Wait mode

Press `H` while playing (or pick **Training > Wait mode**) and the song waits for
you. Play on time and it runs as usual; let a note's window pass and the music stops
with that note on the line until you hit it (every pad of it, for a chord). It then
counts four beats at the song's tempo and carries on from there. A note it waited for counts as GOOD and is left out of the
timing figures, and a run with wait mode on sets no best score.

### Replays and ghost runs

Finish a song at full speed (no loop, no wait mode) and the hits of your
highest-scoring run are kept. The next time you play it, the score panel shows
**BEST +250** or **BEST -250**: how far ahead or behind that run you are at this
point in the song. **Training > Watch best run** plays it back. Replays live beside
the scores, in `replays/`. One stops counting if the chart, lane layout or judging
windows change.

### Make a video of a run

To put what the game showed on top of a video of you drumming, press `V` on the
results screen. It draws the run again from your hits (lanes, notes, combo and
score, nothing else) as a 1920x1080, 60 fps file in `DrumFreaks/videos` in your
home folder. It needs FFmpeg.

| Choice | |
|---|---|
| Lanes on the | right, left or middle |
| Background | **Transparent (.mov):** put it on a track above your footage. **Black (.mp4):** for editors that cannot read transparency; put it above and blend with *Screen* (it washes out over bright footage) |
| Sound | song and drums, drums only, song only, or the count-in only |

Line it up with your footage by the count-in clicks, which are always there.
Transparent files are large, roughly 0.5 GB a minute, and a song takes about two
to three times its length to write. It works for a finished run at full speed
with no loop or wait mode; for your best run, watch it (**Training > Watch best
run**) and press `V` at the end. Songs are usually copyrighted, and video sites
may flag them.

### Speed trainer

Press `T` in practice mode (or pick **Training > Speed trainer**, which starts at 60%)
and mark a loop with `1` and `2`. Play the loop; after **two clean passes in a row** the
speed goes up one step (5%), until you reach full speed. A pass is clean when you hit
every note, none of your hits were strays, and at least 80% were perfect. Anything
else starts the count over. The panel shows the count and a "Clean! Up to 65%" line.
Like all practice, it sets no best score.

## Weak spots and the timing test

**Training > Weak spots** reopens the last song you played with its worst bars
looped (paused first; `W` moves to the next worst, `[` and `]` slow it down).
Every run is kept, in `history/` beside the scores, so this works after a restart.

**Training > Timing test** is sixteen bars of steady quarter notes on the snare. Nothing
is saved; the results screen shows the average early or late and the spread.

**Setup > Settings > Diagnostics overlay** opens every song with the F3 overlay on.

## Warm-ups

**Training > Warm-ups** puts together a set of drills that need no chart and plays
them one after another on the normal play screen, with the click and timing meter.

1. Set the tempo of the whole set, 40 to 220 BPM: `Left` and `Right` (Shift steps by
   10), or the slider.
2. Check the drills you want with `Space` or a click. `Tab` changes the group. The
   number in the box is its place in the order, and the line under the list shows
   the order and how long the set takes. `C` clears it.
3. `Enter` starts. With nothing checked it plays the highlighted drill alone.

The panel on the right shows how the highlighted drill goes, at your tempo: which hand
strikes which drum, high for an accent and low for a ghost note, over its sticking.

| Group | Drills |
| --- | --- |
| Basics | Pad check (each pad in turn, one bar each), single strokes in 8ths and 16ths, triplets, timing test |
| Rudiments | Single stroke four and seven; double and triple strokes; five, six, seven and nine stroke rolls; single, double and triple paradiddles; paradiddle-diddles |
| Grooves | Quarter-note and eighth-note rock, ride groove, four on the floor, off-beat hi-hat, sixteenth hi-hats, half-time, ghost notes, paradiddle groove, shuffle, half-time shuffle, slow blues, jazz ride, bossa nova |
| Fills | Three bars of rock and a one-bar fill that lands on the crash: a two-beat snare fill; eighths, sixteenths and triplets down the kit; paradiddles; six stroke rolls; right-left-kick; and one that ends with the crash on 4-and |
| Kick patterns | Kick on 3-and and 2-and, off-beat, eighths, quarters and eighths, sixteenth pickups, doubles, syncopated, shuffle, hands then feet, triplet feet, samba feet |

Before each drill there is one bar's rest, with the
click going on, while the lanes say what is next, its sticking and the beats left. The
first one is announced in the count-in.

Notes say which hand plays them: a white **R** on the right of the bar, a black **L**
on the left, so a double or a paradiddle can be seen as well as read. They are for a kit
set up right-handed (right hand on the hi-hat or ride); if yours is the other way round,
swap them. The letters are only a guide: the game cannot tell which hand you used. A
strip under the pads scrolls the same letters toward a mark: large for an accent, small
for a ghost note, with a dot for a foot. Feet get no R or L. Songs have no letters, but
a JSON chart can give a note `"hand": "L"` or `"R"`.

Accented strokes are drawn as full notes and the rest as ghost notes. Drills set no best
score and are not kept in your history. Flams and drags are left out: their grace notes
come too close to the main note for a pad and the hit windows to tell apart.

When a set is finished, leave its results (`Esc`) and you are offered another round
5 BPM faster. Left and Right change that tempo, `Enter` goes again and `Esc` stops.
Quitting part way does not ask.

**Training > Today's practice** is the same screen with three drills already checked
and a tempo set: a rudiment to warm up, then drills for the drums you have missed
most in your latest songs, changing from day to day. Change anything, then `Enter`.
When the set is over and you stop, it goes on to loop the weak bars of the last song
you played.

## Progress

**Training > Progress** shows the time you spent playing today, in the last seven
days and in all, with a bar for each of the last 14 days. Beside it is each song:
how often you played it, and the accuracy of your whole runs at full speed, as a
line and as the change since the first. Time is counted from the first hit of a
run to its last. Song runs from before this screen existed are counted; warm-ups
and drills are counted from now on.

## Menus from the kit

With a kit connected, the menus work from the pads. A hit is ignored for a moment
after a screen changes.

| Pad | Does |
|---|---|
| High tom, mid tom | up, down |
| Hi-hat, ride | left, right |
| Snare, right crash | choose |
| Left crash | back |
| Floor tom | favourite (song list), next group (warm-ups), next tab (Get songs) |

In **Warm-ups** the snare checks a drill and the right crash starts. Paused or on
the results, the snare is `Enter` and the left crash `Esc`. Recording, editing,
calibrating and learning pads still need the keyboard or mouse.

**Favourites:** `F2` (or the floor tom) marks the chosen song with a star. The
**Favourite** sort, on `Tab`, lists those first.

## New versions

Once a day the game asks GitHub for the number of the latest release, and if it is
newer the main menu says so: `U` or a click opens the download page. Nothing about
you or your songs is sent, and nothing is downloaded by itself. **Settings > Check
for updates** turns it off.

## Calibrating latency

```bash
drumgame --calibrate
```

Hit any pad on every click for about 25 seconds. The game pairs each hit with
the nearest click, takes the median gap, and suggests an `audio.offset_ms` that
cancels it. Press Enter to save it (to `saved.json`, see above), R to run it again, Esc to leave without saving. If your timing is too
uneven or you hit too few clicks it asks you to retry instead of guessing.

The number covers audio output delay, input delay and your own habit together,
because the judge cannot tell them apart. Do it on the kit, wearing whatever
you play with: keyboard hits are only timed once per frame. The result is the
absolute offset, not a change on top of the current one. If it is far from 0
(say over 100 ms), look at the audio setup before trusting it.

**A screen that lags** (a TV, some monitors) needs its own number. On the result,
press V instead of Enter: the sound offset is saved and a second, silent pass
starts, where you hit each falling note as it reaches the line. That sets
`video.visual_offset_ms`, which moves only what is drawn (notes, count-in and
song video), never the judging. Positive draws earlier. You can also nudge it in
Setup > Settings.

If a run at full speed is steadily early or late (10 ms or more over at least 20
hits), the results screen offers to fix it: press `O` to save the corrected
offset, and `O` again to undo. It is not offered after keyboard hits with a kit
connected.

## Configuration

**Setup > Settings** in the menu changes the common ones without editing a file:
audio and visual offsets (Shift for steps of 10), scroll speed, lane layout, reduced motion, and
which keyboard key plays each lane (Enter on a lane, then press the key; Backspace
unbinds; the keys the game itself uses are refused). Esc saves and goes back. These
go in `saved.json` and win over `config.toml`; **Reset saved settings** removes them.

Defaults live in [`drumgame/data/default.toml`](drumgame/data/default.toml),
which documents every setting. Put overrides in
`~/.config/drumgame/config.toml` (or pass `--config FILE`); only the keys you
set change. Example:

```toml
[input]
midi_port = "TD-17"
midi_channel = 10

[midi_map]
58 = ""          # ignore this note
60 = "tom_floor"

[judge]
perfect_ms = 40
```

## Hit sounds and volumes

Keyboard players hear a drum sound for each key: a kick, snare, hats, toms, crashes
and ride, synthesised in code (no sound files). With an e-kit the sounds are off by
default, since the pads already make their own; **Setup > Settings > Hit sounds** can
make it `Always` (pads too) or `Off`. The same screen sets the volume of the music, the
click and the hit sounds, 0 to 100 (Shift steps by 20). In `config.toml` they are
`audio.music_volume`, `audio.click_volume`, `audio.hit_volume` and `audio.hit_sounds`.

The menus make small sounds too (a tick when you move, a chime when you choose,
a falling blip for back, a low buzz for something that is not available), at
**Menu sound volume** in Settings (`audio.menu_volume`, 0 is silent). The cards slide in
when a page opens and the chosen card glides out; **Reduce motion** turns that
and the moving grid off.

A hit sound starts on the next audio buffer after the game sees the key, so it can
trail the key by a frame and a buffer. That does not affect scoring, only how it feels.

## Backing audio

A chart can name an audio file (`"audio": {"file": "song.ogg", "offset_ms": 0}`
in the JSON format; a `.dtx` file names its own). It is looked up next to the
chart. wav, mp3, ogg and flac play. `offset_ms` is where the first sample of the
file falls in the song: positive means it starts later. A file that is missing
or cannot be decoded is a warning, and the chart still plays.

A chart can also name a banner (`"image": "banner.png"`), shown beside the song
title. Titles in Japanese, Chinese or Korean are drawn with a system CJK font
(Noto Sans CJK, Source Han Sans and a few others are tried); without one they show
as boxes.

With a backing track the metronome only plays the count-in, because a click
over music is noise.

The click and the song are mixed into one buffer and played through
[miniaudio](https://github.com/irmen/pyminiaudio). The song clock follows the
sound card's own sample counter, so the music and the judging cannot drift apart
however long the song, and a larger `audio.buffer` only delays the sound without
making the timing less accurate. The game knows how long the buffer is and
compensates, which leaves `audio.offset_ms` (see calibration above) for
whatever the sound system adds on top. If audio cannot be opened the game says
so and plays silently.

## Charts

Charts and audio are user-supplied. `songs/` is git-ignored; do not commit
copyrighted tabs, charts or audio.

The internal format is JSON with musical time in ticks plus a tempo map:

```json
{
  "title": "Example",
  "artist": "Example",
  "resolution": 480,
  "tempos": [{"tick": 0, "bpm": 120.0}],
  "time_signatures": [{"tick": 0, "numerator": 4, "denominator": 4}],
  "notes": [{"tick": 0, "lane": "kick"}, {"tick": 480, "lane": "snare", "ghost": true}],
  "sections": [{"tick": 0, "name": "Intro"}]
}
```

Lanes: `crash_l, hihat, hh_pedal, snare, tom_hi, kick, tom_mid, tom_floor,
crash_r, ride`.

### Guitar Pro files

`drumgame song.gp5` (or `.gp4`, `.gp3`) plays the first percussion track, with
repeats and alternative endings played out in full, and follows tempo and
time-signature changes. Section markers become the sections shown on the song
map. Notes are mapped with the same General MIDI table as the MIDI importer, and
any note it has no lane for is listed in a warning. Ghost notes are kept. There is
no backing audio. If the file has more than one drum track, the first is used and
the warning names them all; pick another with `--track N` (the track's number in
Guitar Pro, from 1).

Guitar Pro 6, 7 and 8 files (`.gpx`, `.gp`) are a different format and are not
read: use File > Export > Guitar Pro 5 (or MIDI) in Guitar Pro.

### DTXMania charts

`drumgame song.dtx` reads the drum channels, tempo changes (`#BPM`,
`#BASEBPM`, channels 03 and 08), measure lengths and the first backing track
(channel 01; a chart without one but with a large sample on a sound-effect
channel uses that), and prints how many notes landed on each lane so you can check it
looks right. The banner named by `#PREIMAGE` is shown beside the title. The first movie chip (channel 54 or 5A) starts the song's video. Guitar and bass channels and drum samples are ignored, as are any
backing samples after the first. File names are matched ignoring case, since
charts made on Windows often get the case wrong.

The channel-to-lane table is in `drumgame/chart/importers/dtx.py`
(`DRUM_CHANNELS`). The channel numbers match DTXMania's own source; which lane
each lands on is a choice, so change it there if you prefer another layout (for
example, "cymbal" is the right-hand crash and "left cymbal" the left one). Hidden
chips are ignored.

The MIDI importer reads channel 10 using the General MIDI drum map, keeps the
file's own tick resolution, and prints a warning for notes it cannot map or
for files with nothing on channel 10.

## Recording a chart

**Setup > Record a chart**: set the tempo, how hits snap to the grid (1/8 to 1/32,
triplets, or off) and whether you want the click, then press Enter and play after
the count of four. Enter stops; Enter again saves. The chart lands in
`Recordings/` in your songs folder and appears in the song list. Soft hits are
saved as ghost notes. Charts are in 4/4 at one tempo.

To play along to a song, start it from the command line:

```bash
drumgame --record --backing song.mp3
```

The game listens for the tempo and for where the first bar starts, and lines the
song up with the count-in. The audio is copied beside the chart.

`drumgame --detect-tempo song.mp3` prints what it hears without recording. It
assumes one steady tempo. It can be out by half or double (a 208 BPM song reads as
104), and the first beat of the bar is the shakiest guess (it may pick beat 3). Correct either with
`--bpm` and `--first-beat`. With `--bpm` and no `--first-beat`, the first bar is
taken to be at the very start of the file.

## Editing a chart

**Setup > Edit a chart** and choose a song (or `drumgame song.dtx --edit`). Each
drum has a row, two bars at a time.

| Keys | |
|---|---|
| Arrows, PageUp/PageDown, Home/End | move the cursor |
| Enter, or a click | add or remove a note |
| G, or a right click | ghost note |
| S | snap: 1/8 to 1/32, and triplets |
| Space | play from the cursor; L loops the two bars, C turns the click off |
| [ and ] | tempo, by 1 BPM (Shift: 0.1) |
| - and = | start the audio sooner or later, by 10 ms (Shift: 1) |
| Ctrl+Z, Ctrl+Y | undo, redo |
| Ctrl+S | save |

Saving writes `Title (edited).json` beside the original, which is never changed.
The editor cannot yet add tempo changes, change time signatures or copy bars.

## Exporting a chart

```bash
drumgame song.gp5 --export song.dtx    # for DTXMania
drumgame song.dtx --export song.mid    # for a sequencer or notation program
```

The name picks the format: `.mid`, `.dtx` or `.json`. Audio, video and pictures are
not copied: a `.dtx` names them, so put it in the same folder as the originals or
copy them across (you are told which are missing). MIDI holds notes, tempo, time
signatures and section names. DTX has no ghost notes or section names, and the game
does not keep the difference between an open and a closed hi-hat, so every hi-hat
note is written as closed.

## Feature switches

`drumgame/features.py` lists the features that can be turned off, and `SHIPPED`
there is what a release does. Put unfinished work in as `False` until it is ready.

In a source checkout you can override a switch with a `.env` file beside
`pyproject.toml` (ignored by git), or with an environment variable, which wins:

```bash
echo DRUMGAME_TITLE_SCREEN=0 >> .env     # go straight to the main menu
DRUMGAME_TITLE_SCREEN=1 uv run drumgame  # show it this once
```

## Making a release

1. Set `version` in `pyproject.toml` and merge it.
2. Tag that commit and push the tag: `git tag v0.1.0 && git push origin v0.1.0`.
3. The **Installers** workflow builds the three downloads (Windows, Intel Mac, Linux), starts each one to check it,
   and puts them in a draft release, with the source of the LGPL code they contain
   (listed in `packaging/sources.toml`; update it when those packages are upgraded).
4. Try them, then press **Publish** on the draft.

The Apple silicon download is built separately and can arrive a little after a release. It has not been tried on a real Mac.

PyPI is separate and optional: once a trusted publisher is set up on pypi.org
(workflow `publish.yml`, environment `pypi`), run **Publish to PyPI** from the Actions tab.

File names carry no version, so `releases/latest/download/<file>` always points to
the newest one. To test a build without a release, run the workflow from the Actions tab.

## How it fits together

```mermaid
flowchart LR
    subgraph input
        MIDI[MIDI pads<br/>midi_in] --> Q[(hit queue)]
        KEY[keyboard<br/>keyboard_in] --> Q
    end
    subgraph charts
        IMP[importers<br/>dtx, midi, guitarpro] --> CH[Chart<br/>ticks + tempo map]
        WARM[warm-ups<br/>built in code] --> CH
    end
    CH --> NOTES[timed notes]
    subgraph play ["play screen"]
        Q --> J[Judge]
        NOTES --> J
        CLK[song clock] --> J
        J --> HW[highway + panel]
        J --> REP[report -> results]
    end
    AUD[audio engine<br/>miniaudio callback] -- "sample counter" --> CLK
    PROG[program: click + music<br/>mixed up front] --> AUD
    SND[hit sounds] --> AUD
    MENU[hubs, song list, settings<br/>on a Session] --> J
```

The one idea worth knowing: the click and the backing song are mixed into a
single buffer before the song starts, and the sound card's callback reports
which sample it is playing. The song clock follows that, so a long song cannot
drift. Hits are stamped when they arrive (in the MIDI callback thread, or once
per frame for the keyboard) and converted to song time, so the frame rate does
not matter. The rest is screens drawn on top of that.

Folders: `drumgame/chart` (model, importers, timing, warm-ups), `drumgame/input`,
`drumgame/game` (clock, audio, judge, highway, practice, report, theme, art) with
`game/screens` (one class per screen), and `main.py`, which owns the window,
MIDI and audio for the whole session.

## Art

Apart from the mascot picture, everything you see is drawn by the game: SVG
files in `drumgame/assets/svg/` (the drum, cymbal, hi-hat and pedal icons, the
emblem, the crowd), SVG built in code from templates in
`drumgame/game/art.py` (panels, cards, slanted buttons, cymbal medals, the drumstick, stars,
key caps) and `drumgame/game/highway.py` (lanes, notes, footprints, pads).
The stage lights in `drumgame/game/theme.py` are one numpy field in an 8-bit
picture; rotating its palette sweeps them for the cost of one blit.
pygame's own SVG loader (`pygame.image.load_sized_svg`) renders each at the
exact size it is needed; `drumgame/game/svg.py` caches the results, so a frame
is only blits.

To change a picture, edit its `.svg` file in any text or vector editor and run
the game. The renderer is small, so keep to what it supports: shapes, paths,
solid fills and strokes, and linear or radial gradients with
`gradientUnits="userSpaceOnUse"`; no filters, masks, clip paths, text or CSS.
Icons are painted in key colours (`#ff00ff`, with `#ff80ff` for highlights and
`#800080` for shadows) that the game swaps for each lane's colour. `uv run
pytest tests/test_art.py` checks that every asset still loads.

Notes move at a steady speed (`Highway.y_at`), and the middle of a note's bar
reaches the hit line exactly at its time. The shape riding the bar is animated by
the beat of the song's own time, from pictures drawn when the highway is built.

## Credits

The interface is set in Barlow Semi Condensed by Jeremy Tribby and, for titles
and big numbers, Kanit by Cadson Demak. Both are bundled under the SIL Open
Font License (`OFL.txt` and `OFL-Kanit.txt` in `drumgame/data/fonts/`). The look
takes after Konami's GITADORA and DTXManiaNX; none of their artwork is used.

## Development

```bash
uv run pytest                 # the tests
uv run ruff check .           # lint
uv run ruff format --check .  # formatting
uv run mypy                   # types
uv run pytest --cov           # tests with a coverage report (line and branch)
```

GitHub Actions runs lint, types and the tests on Linux for every pull request (the
minutes are limited), and the full Linux, macOS and Windows matrix, plus the package
install check on all three, after a merge to main or on demand (Actions tab, Run workflow). One Linux job measures coverage, prints the table in the
run's summary, keeps `coverage.xml` as a download, and **fails if coverage drops
below the floor** (`fail_under` in `pyproject.toml`, 90% now; it is about 93%).
Raise the floor when coverage has risen; add tests rather than lowering it.

Game logic (`chart/`, `game/judge.py`, `game/clock.py`, `game/metronome.py`,
`input/mapping.py`, `input/midi_in.py`) has no pygame imports and is covered by
unit tests. Rendering lives in `game/highway.py`, `game/screens/` and the art
kit (`game/art.py`, `game/chrome.py`, `game/svg.py`, `assets/svg/`).

# Download Songs:
You can download songs through here: https://docs.google.com/spreadsheets/d/1OVqANm4Ws-tw8BQt-Oe5LZ57mXUdzMoQ6QA7LpXYxU4/edit?gid=923480281#gid=923480281

## License

DrumFreaks is released under the [MIT License](LICENSE), © 2026 Cyrus Mante. That covers
the code and also the music, voice clips, mascot and artwork in `drumgame/assets/`.

The bundled fonts, Barlow Semi Condensed and Kanit, are under the SIL Open Font License
(`drumgame/data/fonts/`). Songs you import or download are not part of the project and
belong to their own authors.

The installers also contain other people's libraries. Their licenses are in
`THIRD_PARTY_LICENSES.txt` inside the installed game's `_internal` folder; it is made
from what each build really contains by `packaging/third_party.py`.
