"""Exported charts read back with the same notes at the same moments."""

import pytest

from drumgame import main
from drumgame.chart.exporters import export_chart
from drumgame.chart.importers.dtx import import_dtx
from drumgame.chart.importers.midi import import_midi
from drumgame.chart.model import (
    AudioRef,
    Chart,
    Note,
    SampleRef,
    Section,
    TempoEvent,
    TimeSigEvent,
    VideoRef,
)
from drumgame.chart.timing import chart_tempo_map, resolve_notes
from drumgame.lanes import LANES

RES = 960  # finer than the DTX importer's own 480


def song(**extra) -> Chart:
    """Every lane; triplets; 4/4, then 3/4, then 7/8, then 4/4 with two tempos."""
    bar = 4 * RES
    notes = [Note(i * RES // 3, lane) for i, lane in enumerate(LANES)]
    notes += [Note(bar + RES, "kick"), Note(bar + 3 * RES, "snare")]  # the 3/4 bar and on
    notes += [Note(bar + 3 * RES + 7 * RES // 2 + i * RES, "ride") for i in range(6)]
    return Chart(
        title="Round trip",
        artist="Tester",
        resolution=RES,
        tempos=[TempoEvent(0, 120.0), TempoEvent(bar, 90.5), TempoEvent(3 * bar + 5, 200.0)],
        time_signatures=[
            TimeSigEvent(0, 4, 4),
            TimeSigEvent(bar, 3, 4),
            TimeSigEvent(bar + 3 * RES, 7, 8),
            TimeSigEvent(bar + 3 * RES + 7 * RES // 2, 4, 4),
        ],
        notes=notes,
        **extra,
    )


def timed(chart):
    return sorted((n.time, n.lane) for n in resolve_notes(chart.notes, chart_tempo_map(chart)))


def assert_same_notes(found, expected):
    a, b = timed(found), timed(expected)
    assert [lane for _, lane in a] == [lane for _, lane in b]
    assert [t for t, _ in a] == pytest.approx([t for t, _ in b], abs=0.002)


@pytest.mark.parametrize("suffix", [".mid", ".dtx", ".json"])
def test_notes_come_back_where_they_were(tmp_path, suffix):
    chart = song()
    out = tmp_path / f"out{suffix}"
    assert export_chart(chart, out) == []
    found = main.load_chart(str(out))
    assert found.title == "Round trip"
    assert_same_notes(found, chart)
    assert [(s.numerator, s.denominator) for s in found.time_signatures] == [
        (4, 4), (3, 4), (7, 8), (4, 4),
    ]  # fmt: skip


def test_midi_keeps_ghosts_sections_and_text_in_any_language(tmp_path):
    chart = Chart(
        title="Ünïcode 曲",
        notes=[Note(0, "snare", ghost=True), Note(480, "snare")],
        sections=[Section(0, "Intro – 1")],
        audio=AudioRef("song.ogg"),
    )
    out = tmp_path / "out.mid"
    assert "audio" in export_chart(chart, out)[0]
    found = import_midi(out, ghost_velocity=40).chart
    assert [n.ghost for n in found.notes] == [True, False]
    assert (found.title, found.sections[0].name) == ("Ünïcode 曲", "Intro – 1")


def test_dtx_keeps_the_sounds_the_tracks_and_the_video(tmp_path):
    (tmp_path / "bgm.ogg").write_bytes(b"x")
    (tmp_path / "drums.ogg").write_bytes(b"x" * 600_000)  # long enough to be a track
    (tmp_path / "kick.wav").write_bytes(b"x")
    chart = song(
        audio=AudioRef("bgm.ogg", 2000.0),
        layers=[AudioRef("drums.ogg", 2000.0, 70)],
        video=VideoRef("clip.mp4", 2000.0),
        samples={"0K": SampleRef("kick.wav", 80, -20)},
    )
    chart.notes.append(Note(2 * RES, "kick", sample="0K"))
    (tmp_path / "clip.mp4").write_bytes(b"x")
    out = tmp_path / "out.dtx"
    assert export_chart(chart, out) == []
    found = import_dtx(out).chart
    assert (found.audio.file, found.audio.offset_ms) == ("bgm.ogg", pytest.approx(2000, abs=2))
    assert [(a.file, a.volume) for a in found.layers] == [("drums.ogg", 70)]
    assert found.video.file == "clip.mp4"
    assert found.samples["0K"] == SampleRef("kick.wav", 80, -20)
    assert sum(n.sample == "0K" for n in found.notes) == 1


def test_dtx_says_what_it_could_not_hold(tmp_path):
    chart = Chart(
        title="コンニチハ",
        notes=[Note(0, "snare", ghost=True)],
        sections=[Section(0, "Intro")],
        audio=AudioRef("gone.ogg", -50.0),
    )
    out = tmp_path / "out.dtx"
    said = " / ".join(export_chart(chart, out))
    for word in ("before the chart", "ghost", "section", "gone.ogg"):
        assert word in said
    assert import_dtx(out).chart.title == "コンニチハ"


def test_a_title_cp932_cannot_write_is_still_read_back(tmp_path):
    out = tmp_path / "out.dtx"
    export_chart(Chart(title="Ünïcode ; 한글", notes=[Note(0, "kick")]), out)
    assert import_dtx(out).chart.title == "Ünïcode , 한글"


def test_what_cannot_be_written_is_refused(tmp_path):
    with pytest.raises(ValueError, match="cannot export"):
        export_chart(song(), tmp_path / "out.txt")
    with pytest.raises(ValueError, match="measures"):
        export_chart(Chart(notes=[Note(1001 * 1920, "kick")]), tmp_path / "out.dtx")
    with pytest.raises(ValueError, match="MIDI"):
        export_chart(Chart(resolution=40000, notes=[]), tmp_path / "out.mid")


def test_the_command_line_exports_and_never_overwrites_its_source(tmp_path, capsys):
    source = tmp_path / "beat.json"
    assert main.main(["--export", str(source)]) == 0
    assert main.main([str(source), "--export", str(tmp_path / "beat.mid")]) == 0
    before = source.read_bytes()
    assert main.main([str(source), "--export", str(source)]) == 2
    assert main.main([str(source), "--export", str(tmp_path / "beat.txt")]) == 2
    assert source.read_bytes() == before
    assert "writing over" in capsys.readouterr().err
