import pytest

from drumgame.chart.importers.dtx import DRUM_CHANNELS, import_dtx
from drumgame.chart.timing import chart_tempo_map

RES = 480
BAR = RES * 4


def dtx(tmp_path, body, name="song.dtx", encoding="utf-8"):
    path = tmp_path / name
    path.write_bytes(body.strip().replace("\n", "\r\n").encode(encoding))
    return path


def notes(result, lane=None):
    return [(n.tick, n.lane) for n in result.chart.notes if lane in (None, n.lane)]


def test_chips_land_at_their_slot_within_the_measure(tmp_path):
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#00113: 01000100\n#00212: 0001\n"))
    # "#00113" is measure 001, channel 13: slots 0 and 2 of 4, so the start and the middle.
    assert notes(r, "kick") == [(BAR, "kick"), (BAR + BAR // 2, "kick")]
    # "#00212: 0001" is measure 002 with two slots; the chip is in the second.
    assert notes(r, "snare") == [(2 * BAR + BAR // 2, "snare")]


def test_every_mapped_channel_produces_its_lane(tmp_path):
    body = "#BPM: 100\n" + "\n".join(f"#000{ch}: 01" for ch in DRUM_CHANNELS)
    r = import_dtx(dtx(tmp_path, body))
    assert {lane for _, lane in notes(r)} == set(DRUM_CHANNELS.values())


def test_header_with_and_without_colon_and_comments(tmp_path):
    r = import_dtx(
        dtx(tmp_path, "; a comment\n#TITLE My Song\n#ARTIST: Someone\n#BPM 90\n#00013: 01\n")
    )
    assert (r.chart.title, r.chart.artist) == ("My Song", "Someone")
    assert r.chart.tempos[0].bpm == 90
    assert r.warnings == []


def test_missing_bpm_warns_and_assumes_120(tmp_path):
    r = import_dtx(dtx(tmp_path, "#00013: 01\n"))
    assert r.chart.tempos[0].bpm == 120
    assert any("#BPM" in w for w in r.warnings)


def test_tempo_changes_add_basebpm_to_channels_03_and_08_but_not_to_bpm(tmp_path):
    body = """
#BPM: 100
#BASEBPM: 60
#BPM0A: 40
#00103: 3C
#00208: 0A
#00013: 01
"""
    r = import_dtx(dtx(tmp_path, body))
    tempos = [(t.tick, t.bpm) for t in r.chart.tempos]
    # start 100 (BASEBPM not added); 60 + 0x3C = 120; 60 + 40 = 100
    assert tempos == [(0, 100.0), (BAR, 120.0), (2 * BAR, 100.0)]


def test_undefined_extended_tempo_warns(tmp_path):
    r = import_dtx(dtx(tmp_path, "#BPM: 100\n#00008: 05\n#00013: 01\n"))
    assert any("#BPM05" in w for w in r.warnings)


def test_measure_length_changes_the_signature_and_shifts_later_measures(tmp_path):
    body = "#BPM: 120\n#00002: 0.75\n#00102: 0.875\n#00202: 1\n#00013: 01\n#00113: 01\n#00213: 01\n"
    r = import_dtx(dtx(tmp_path, body))
    sigs = [(s.tick, s.numerator, s.denominator) for s in r.chart.time_signatures]
    assert sigs == [(0, 3, 4), (3 * RES, 7, 8), (3 * RES + 7 * RES // 2, 4, 4)]
    assert [t for t, _ in notes(r)] == [0, 3 * RES, 3 * RES + 7 * RES // 2]


def test_a_measure_length_holds_until_it_is_changed(tmp_path):
    body = "#BPM: 120\n#00102: 0.5\n#00013: 01\n#00113: 01\n#00213: 01\n#00313: 01\n"
    r = import_dtx(dtx(tmp_path, body))
    assert [t for t, _ in notes(r)] == [0, BAR, BAR + BAR // 2, 2 * BAR]
    sigs = [(s.tick, s.numerator, s.denominator) for s in r.chart.time_signatures]
    assert sigs == [(0, 4, 4), (BAR, 2, 4)]


def test_notes_are_in_the_right_place_in_seconds(tmp_path):
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#00013: 01\n#00113: 01\n"))
    tm = chart_tempo_map(r.chart)
    assert tm.tick_to_seconds(r.chart.notes[1].tick) == pytest.approx(2.0)  # one 4/4 bar at 120


def test_backing_track_offset_and_case_insensitive_file(tmp_path):
    (tmp_path / "Bgm.OGG").write_bytes(b"x")
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#WAV01: bgm.ogg\n#00101: 01\n#00013: 01\n"))
    assert r.chart.audio.file == "Bgm.OGG"  # as spelled on disk
    assert r.chart.audio.offset_ms == pytest.approx(2000.0)  # chip at measure 1, 120 bpm
    assert r.warnings == []


def test_backing_track_missing_file_and_undefined_wav(tmp_path):
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#WAV01: gone.wav\n#00001: 01\n#00013: 01\n"))
    assert r.chart.audio.file == "gone.wav" and any("not found" in w for w in r.warnings)
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#00001: 05\n#00013: 01\n"))
    assert r.chart.audio is None and any("#WAV05" in w for w in r.warnings)


def test_later_backing_samples_warn_and_only_the_first_is_used(tmp_path):
    (tmp_path / "a.wav").write_bytes(b"x")
    body = "#BPM: 120\n#WAV01: a.wav\n#WAV02: b.wav\n#00001: 01\n#00101: 02\n#00013: 01\n"
    r = import_dtx(dtx(tmp_path, body))
    assert r.chart.audio.file == "a.wav" and any("only the first" in w for w in r.warnings)


def test_windows_path_separators_in_wav_names(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "bgm.wav").write_bytes(b"x")
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#WAV01: sub\\bgm.wav\n#00001: 01\n#00013: 01\n"))
    assert r.chart.audio.file == "sub/bgm.wav"


def test_shift_jis_titles(tmp_path):
    r = import_dtx(
        dtx(tmp_path, "#TITLE: 日本語のタイトル\n#BPM: 120\n#00013: 01\n", encoding="cp932")
    )
    assert r.chart.title == "日本語のタイトル"


def test_malformed_chips_are_skipped_with_one_warning(tmp_path):
    body = "#BPM: 120\n#00013: 010\n#00012: 0Z!!\n#00011: 0100\n"
    r = import_dtx(dtx(tmp_path, body))
    assert notes(r) == [(0, "hihat")]
    assert sum("malformed" in w for w in r.warnings) == 1


def test_other_instruments_are_ignored_and_counted(tmp_path):
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#00013: 01\n#00020: 01\n#000A1: 0101\n"))
    assert len(r.chart.notes) == 1 and r.ignored_chips == 3


def test_no_drum_notes_warns(tmp_path):
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#00020: 01\n"))
    assert any("no drum notes" in w for w in r.warnings)


def test_duplicate_chips_collapse(tmp_path):
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#00013: 01\n#00013: 01\n"))
    assert len(r.chart.notes) == 1


def test_summary_and_main_loader(tmp_path, capsys):
    from drumgame.main import load_chart

    path = dtx(tmp_path, "#TITLE: T\n#BPM: 120\n#00013: 0101\n#00012: 01\n")
    chart = load_chart(str(path))
    assert chart.title == "T" and len(chart.notes) == 3
    assert "imported 3 notes (kick 2, snare 1)" in capsys.readouterr().err


def test_imported_chart_round_trips_through_json(tmp_path):
    from drumgame.chart.model import Chart

    r = import_dtx(dtx(tmp_path, "#BPM: 140\n#00002: 0.75\n#00013: 01010101\n#00112: 01\n"))
    r.chart.save(tmp_path / "out.json")
    again = Chart.load(tmp_path / "out.json")
    assert again.notes == r.chart.notes and again.time_signatures == r.chart.time_signatures


def test_utf16_files_with_a_byte_order_mark(tmp_path):
    path = tmp_path / "u16.dtx"
    path.write_bytes(
        "#TITLE: 紅蓮華\r\n#BPM: 135\r\n#00113: 01\r\n".encode("utf-16")
    )  # adds the BOM
    r = import_dtx(path)
    assert r.chart.title == "紅蓮華" and r.chart.tempos[0].bpm == 135 and len(r.chart.notes) == 1


def test_trailing_comments_on_headers_are_dropped(tmp_path):
    (tmp_path / "song.ogg").write_bytes(b"x")
    r = import_dtx(
        dtx(
            tmp_path,
            "#TITLE: Name ;a note\n#BPM: 120 ;tempo\n#WAV01: song.ogg\t;BGM\n#00001: 01\n#00013: 01\n",
        )
    )
    assert r.chart.title == "Name" and r.chart.tempos[0].bpm == 120
    assert r.chart.audio.file == "song.ogg" and r.warnings == []


def test_preimage_becomes_the_banner_matched_ignoring_case(tmp_path):
    (tmp_path / "Banner.PNG").write_bytes(b"x")
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#PREIMAGE: banner.png\n#00013: 01\n"))
    assert r.chart.image == "Banner.PNG"
    r = import_dtx(dtx(tmp_path, "#BPM: 120\n#PREIMAGE: gone.png\n#00013: 01\n"))
    assert r.chart.image is None  # no file, no banner, and no fuss


def test_banner_survives_json_and_is_found_next_to_the_chart(tmp_path):
    from drumgame.chart.model import Chart
    from drumgame.main import find_chart_image

    chart = Chart(image="art/cover.png")
    chart.save(tmp_path / "c.json")
    assert Chart.load(tmp_path / "c.json").image == "art/cover.png"
    assert find_chart_image(chart, str(tmp_path / "c.json")) is None  # file not there yet
    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "cover.png").write_bytes(b"x")
    assert find_chart_image(chart, str(tmp_path / "c.json")) == tmp_path / "art" / "cover.png"
    assert find_chart_image(Chart(), str(tmp_path / "c.json")) is None


def test_hidden_chips_are_ignored(tmp_path):
    body = (
        "#BPM: 120\n" + "\n".join(f"#000{c:02X}: 01" for c in range(0x31, 0x3D)) + "\n#00013: 01\n"
    )
    r = import_dtx(dtx(tmp_path, body))
    assert [lane for _, lane in notes(r)] == ["kick"] and r.ignored_chips == 12
