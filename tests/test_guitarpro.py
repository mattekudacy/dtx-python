from types import SimpleNamespace

import pytest

guitarpro = pytest.importorskip("guitarpro")
from guitarpro import models as m  # noqa: E402

from drumgame.chart.importers.guitarpro import import_guitarpro, play_order  # noqa: E402
from drumgame.chart.timing import chart_tempo_map  # noqa: E402

Q = 960  # ticks in a quarter note


def make_gp(
    path, measures, tempo=120, title="Song", artist="Band", extra_tracks=(), percussion=True
):
    """Write a .gp5 with a drum track. Each measure is a dict:
    beats=[(offset, midi_note, duration_value, flags)], num, den, open, close, alt, marker,
    tempo (a tempo change on its first beat), voice (1 or 2)."""
    song = m.Song()
    song.title, song.artist, song.tempo = title, artist, tempo
    track = song.tracks[0]
    track.name = "Drums"
    track.isPercussionTrack = percussion
    track.channel.channel = track.channel.effectChannel = (
        9 if percussion else 0
    )  # 9 is the drum channel
    for name in extra_tracks:
        extra = m.Track(song, number=len(song.tracks) + 1, name=name, isPercussionTrack=True)
        song.tracks.append(extra)
    song.measureHeaders.clear()
    for t in song.tracks:
        t.measures.clear()
    cur = Q
    for i, spec in enumerate(measures):
        header = m.MeasureHeader(
            number=i + 1, start=cur,
            timeSignature=m.TimeSignature(spec.get("num", 4), m.Duration(spec.get("den", 4))),
            isRepeatOpen=spec.get("open", False), repeatClose=spec.get("close", -1),
            repeatAlternative=spec.get("alt", 0),
            marker=m.Marker(title=spec["marker"]) if spec.get("marker") else None,
        )  # fmt: skip
        song.addMeasureHeader(header)
        for t in song.tracks:
            t.measures.append(m.Measure(t, header))
        voice = track.measures[-1].voices[spec.get("voice", 1) - 1]
        for k, (off, key, dur, *flags) in enumerate(spec.get("beats", [])):
            flags = flags[0] if flags else ()
            beat = m.Beat(
                voice, start=cur + off, duration=m.Duration(value=dur), status=m.BeatStatus.normal
            )
            if "rest" in flags:
                beat.status = m.BeatStatus.rest
            else:
                note = m.Note(beat, value=key, velocity=95, string=1, type=m.NoteType.normal)
                if "tie" in flags:
                    note.type = m.NoteType.tie
                if "ghost" in flags:
                    note.effect.ghostNote = True
                beat.notes.append(note)
            if k == 0 and spec.get("tempo"):
                beat.effect.mixTableChange = m.MixTableChange(
                    tempo=m.MixTableItem(value=spec["tempo"])
                )
            voice.beats.append(beat)
        cur += header.length
    guitarpro.write(song, str(path), version=(5, 1, 0))
    return path


def lanes(result):
    return [(n.tick, n.lane) for n in result.chart.notes]


def test_notes_land_on_gm_lanes_at_gp_ticks(tmp_path):
    path = make_gp(tmp_path / "a.gp5", [
        {"beats": [(0, 36, 4), (Q, 38, 4), (2 * Q, 42, 8), (2 * Q + Q // 2, 49, 8)]},
        {"beats": [(0, 51, 4)]},
    ])  # fmt: skip
    r = import_guitarpro(path)
    assert lanes(r) == [
        (0, "kick"),
        (Q, "snare"),
        (2 * Q, "hihat"),
        (2 * Q + Q // 2, "crash_l"),
        (4 * Q, "ride"),
    ]
    assert r.chart.resolution == Q and r.chart.title == "Song" and r.chart.artist == "Band"
    assert r.warnings == [] and r.track_name == "Drums"


def test_second_voice_ties_rests_and_ghost_notes(tmp_path):
    path = make_gp(tmp_path / "v.gp5", [
        {"beats": [(0, 38, 4, ("ghost",)), (Q, 38, 4, ("tie",)), (2 * Q, 0, 4, ("rest",)), (3 * Q, 36, 4)]},
        {"beats": [(0, 36, 4)], "voice": 2},
    ])  # fmt: skip
    r = import_guitarpro(path)
    got = [(n.tick, n.lane, n.ghost) for n in r.chart.notes]
    assert got == [(0, "snare", True), (3 * Q, "kick", False), (4 * Q, "kick", False)]


def test_timing_in_seconds_matches_the_tempo(tmp_path):
    path = make_gp(tmp_path / "t.gp5", [{"beats": [(0, 36, 4)]}, {"beats": [(0, 36, 4)]}], tempo=90)
    r = import_guitarpro(path)
    tm = chart_tempo_map(r.chart)
    assert tm.tick_to_seconds(r.chart.notes[1].tick) == pytest.approx(4 * 60 / 90)


def test_tempo_and_time_signature_changes_and_markers(tmp_path):
    path = make_gp(tmp_path / "c.gp5", [
        {"beats": [(0, 36, 4)], "marker": "Verse"},
        {"beats": [(0, 36, 4)], "num": 3, "den": 4, "tempo": 60},
        {"beats": [(0, 36, 4)], "num": 6, "den": 8, "marker": "Chorus"},
    ], tempo=120)  # fmt: skip
    r = import_guitarpro(path)
    assert [(t.tick, t.bpm) for t in r.chart.tempos] == [(0, 120.0), (4 * Q, 60.0)]
    sigs = [(s.tick, s.numerator, s.denominator) for s in r.chart.time_signatures]
    assert sigs == [(0, 4, 4), (4 * Q, 3, 4), (7 * Q, 6, 8)]
    assert [(s.tick, s.name) for s in r.chart.sections] == [(0, "Verse"), (7 * Q, "Chorus")]


def test_repeat_section_is_played_out_twice(tmp_path):
    path = make_gp(tmp_path / "r.gp5", [
        {"beats": [(0, 36, 4)]},
        {"beats": [(0, 38, 4)], "open": True},
        {"beats": [(0, 42, 4)], "close": 1},
        {"beats": [(0, 49, 4)]},
    ])  # fmt: skip
    r = import_guitarpro(path)
    names = [lane for _, lane in lanes(r)]
    assert names == ["kick", "snare", "hihat", "snare", "hihat", "crash_l"]
    assert [t for t, _ in lanes(r)] == [i * 4 * Q for i in range(6)]


def test_repeat_with_alternative_endings(tmp_path):
    # A (open) B (ending 1, close)  C (ending 2)  D  -> A B A C D
    path = make_gp(tmp_path / "alt.gp5", [
        {"beats": [(0, 36, 4)], "open": True},
        {"beats": [(0, 38, 4)], "alt": 1, "close": 1},
        {"beats": [(0, 42, 4)], "alt": 2},
        {"beats": [(0, 49, 4)]},
    ])  # fmt: skip
    r = import_guitarpro(path)
    assert [lane for _, lane in lanes(r)] == ["kick", "snare", "kick", "hihat", "crash_l"]


def _headers(*specs):
    return [
        SimpleNamespace(isRepeatOpen=o, repeatClose=c, repeatAlternative=a) for o, c, a in specs
    ]


def test_play_order_cases():
    plain = (False, -1, 0)
    assert play_order(_headers(plain, plain, plain)) == [0, 1, 2]
    # |: 1 2 :|x3 (2 extra passes) 3
    assert play_order(_headers((True, -1, 0), (False, 2, 0), plain)) == [0, 1, 0, 1, 0, 1, 2]
    # a close with no open repeats from the start
    assert play_order(_headers(plain, (False, 1, 0), plain)) == [0, 1, 0, 1, 2]
    # two separate repeats do not interfere
    assert play_order(_headers((True, 1, 0), (True, 1, 0), plain)) == [0, 0, 1, 1, 2]
    # a repeat that never ends is cut off, not run forever
    from drumgame.chart.importers.guitarpro import MAX_MEASURES

    assert len(play_order(_headers((True, 10**9, 0)))) == MAX_MEASURES


def test_errors_and_warnings(tmp_path):
    p = make_gp(tmp_path / "ok.gp5", [{"beats": [(0, 36, 4), (Q, 99, 4)]}])
    r = import_guitarpro(p)
    assert len(r.chart.notes) == 1 and any("MIDI note 99" in w for w in r.warnings)

    guitar = make_gp(tmp_path / "gt.gp5", [{"beats": [(0, 36, 4)]}], percussion=False)
    with pytest.raises(ValueError, match="no drum track"):
        import_guitarpro(guitar)
    r = import_guitarpro(guitar, track=1)  # forcing a track that is not marked percussion
    assert len(r.chart.notes) == 1 and any("not marked as percussion" in w for w in r.warnings)
    with pytest.raises(ValueError, match="does not exist"):
        import_guitarpro(guitar, track=7)

    two = make_gp(tmp_path / "two.gp5", [{"beats": [(0, 36, 4)]}], extra_tracks=["Percussion 2"])
    r = import_guitarpro(two)
    assert any("2 drum tracks" in w for w in r.warnings)
    empty = import_guitarpro(two, track=2)
    assert any("no drum notes" in w for w in empty.warnings)

    for name, what in (("song.gp", "Guitar Pro 7/8"), ("song.gpx", "Guitar Pro 6")):
        (tmp_path / name).write_bytes(b"BCFZ")
        with pytest.raises(ValueError, match=what):
            import_guitarpro(tmp_path / name)
    (tmp_path / "junk.gp5").write_bytes(b"not a guitar pro file at all")
    with pytest.raises(ValueError, match="could not read"):
        import_guitarpro(tmp_path / "junk.gp5")


def test_main_loads_gp_files_with_a_track_option(tmp_path, capsys):
    from drumgame.main import load_chart

    path = make_gp(tmp_path / "m.gp5", [{"beats": [(0, 36, 4), (Q, 38, 4)]}])
    chart = load_chart(str(path))
    assert len(chart.notes) == 2
    assert "imported 2 notes from 'Drums' (kick 1, snare 1)" in capsys.readouterr().err
    assert len(load_chart(str(path), track=1).notes) == 2


def test_imported_gp_chart_round_trips_json(tmp_path):
    from drumgame.chart.model import Chart

    r = import_guitarpro(make_gp(tmp_path / "j.gp5", [{"beats": [(0, 36, 4)], "marker": "A"}]))
    r.chart.save(tmp_path / "o.json")
    assert Chart.load(tmp_path / "o.json").notes == r.chart.notes
