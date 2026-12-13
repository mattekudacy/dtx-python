from pathlib import Path

import pytest

from drumgame.library import demo_song, parse_set_def, scan
from drumgame.scores import Best, Scores


def write(path: Path, text: str, encoding="utf-8"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", "\r\n").encode(encoding))
    return path


SET_DEF = """; made by a tool
#TITLE: Two Songs In One

#L1LABEL: Easy
#L1FILE: easy.dtx
#L3LABEL: Hard
#L3FILE: HARD.dtx
#TITLE: Second
#ARTIST: Someone
#L1FILE: second.dtx
"""


def test_parse_set_def_blocks_labels_and_gaps():
    songs = parse_set_def(SET_DEF)
    assert [s["title"] for s in songs] == ["Two Songs In One", "Second"]
    assert songs[0]["charts"] == [("Easy", "easy.dtx"), ("Hard", "HARD.dtx")]  # level 2 absent
    assert songs[1]["artist"] == "Someone" and songs[1]["charts"] == [("Level 1", "second.dtx")]
    assert parse_set_def("#L1FILE: orphan.dtx\n") == []  # a chart before any #TITLE


def test_set_def_pack_with_metadata_from_the_charts(tmp_path):
    pack = tmp_path / "pack"
    write(
        pack / "set.def",
        "#TITLE: My Song\n#L1LABEL: Basic\n#L1FILE: a.dtx\n#L2LABEL: Master\n#L2FILE: B.DTX\n",
        "utf-16",
    )
    write(
        pack / "a.dtx",
        "#TITLE: ignored\n#ARTIST: The Band\n#BPM: 140\n#PREIMAGE: Banner.png\n#PREVIEW: pre.ogg\n#00013: 01\n",
    )
    write(pack / "b.dtx", "#BPM: 140\n#00013: 01\n")
    (pack / "banner.png").write_bytes(b"x")
    lib = scan(tmp_path)
    assert lib.warnings == []
    (song,) = lib.songs
    assert (song.title, song.artist, song.bpm) == ("My Song", "The Band", 140.0)
    assert [(c.label, c.path.name) for c in song.charts] == [
        ("Basic", "a.dtx"),
        ("Master", "b.dtx"),
    ]
    assert song.banner == pack / "banner.png" and song.preview is None  # no pre.ogg on disk


def test_charts_named_in_a_set_def_are_not_listed_twice(tmp_path):
    write(tmp_path / "set.def", "#TITLE: S\n#L1FILE: a.dtx\n")
    write(tmp_path / "a.dtx", "#BPM: 100\n#00013: 01\n")
    write(tmp_path / "loose.dtx", "#TITLE: Loose\n#BPM: 100\n#00013: 01\n")
    assert [s.title for s in scan(tmp_path).songs] == ["Loose", "S"]


def test_loose_dtx_files_group_by_title_and_other_formats_stand_alone(tmp_path):
    write(tmp_path / "x" / "song-bas.dtx", "#TITLE: Same\n#BPM: 90\n#00013: 01\n")
    write(tmp_path / "x" / "song-ext.dtx", "#TITLE: Same\n#BPM: 90\n#00013: 01\n")
    write(tmp_path / "x" / "other.dtx", "#TITLE: Different\n#00013: 01\n")
    write(tmp_path / "y" / "tab.gp5", "x")
    write(tmp_path / "y" / "tune.mid", "x")
    write(tmp_path / "y" / "notes.txt", "not a chart")
    songs = scan(tmp_path).songs
    assert [s.title for s in songs] == ["Different", "Same", "tab", "tune"]
    same = next(s for s in songs if s.title == "Same")
    assert [c.label for c in same.charts] == ["song-bas", "song-ext"]
    assert next(s for s in songs if s.title == "tab").charts[0].label == "GP5"


def test_missing_files_and_unreadable_headers_warn_but_do_not_stop_the_scan(tmp_path):
    write(
        tmp_path / "p" / "set.def",
        "#TITLE: Broken\n#L1FILE: gone.dtx\n#TITLE: Fine\n#L1FILE: ok.dtx\n",
    )
    write(tmp_path / "p" / "ok.dtx", "#BPM: 100\n#00013: 01\n")
    lib = scan(tmp_path)
    assert [s.title for s in lib.songs] == ["Fine"]
    assert any("gone.dtx" in w for w in lib.warnings)


def test_depth_hidden_folders_and_missing_root(tmp_path):
    write(tmp_path / ".hidden" / "a.dtx", "#TITLE: H\n#00013: 01\n")
    write(tmp_path / "a" / "b" / "c" / "d" / "e" / "f" / "deep.dtx", "#TITLE: Deep\n#00013: 01\n")
    write(tmp_path / "a" / "b" / "ok.dtx", "#TITLE: Ok\n#00013: 01\n")
    assert [s.title for s in scan(tmp_path).songs] == ["Ok"]
    assert scan(tmp_path / "nope").songs == []


def test_the_demo_is_a_song_with_no_path():
    assert demo_song().charts[0].path is None


def test_real_gurenge_pack_if_present():
    root = Path(__file__).resolve().parent.parent / "songs"
    if not (root / "198 - Gurenge" / "set.def").is_file():
        pytest.skip("the Gurenge pack is not in songs/")
    (song,) = [s for s in scan(root).songs if "198" in str(s.folder)]
    assert song.title == "紅蓮華" and song.artist == "LiSA" and song.bpm == 135.0
    assert [c.label for c in song.charts] == ["Basic", "Advanced", "Extreme", "Master", "No LoFi"]
    assert song.banner.name == "banner.png" and song.preview.name == "preview.ogg"


# -- scores -------------------------------------------------------------------


def test_scores_keep_only_improvements_and_survive_a_restart(tmp_path):
    path = tmp_path / "data" / "scores.json"
    chart = tmp_path / "a.dtx"
    s = Scores(path)
    assert s.best(chart) is None
    assert s.record(chart, Best(5000, 0.8, "B", 40))
    assert not s.record(chart, Best(4000, 0.9, "A", 50))  # lower score: not kept
    assert s.record(chart, Best(7000, 0.95, "S", 60))
    again = Scores(path).best(chart)
    assert again == Best(7000, 0.95, "S", 60)
    assert Scores(path).best(tmp_path / "other.dtx") is None
    assert Scores(path).best(None) is None and s.record(None, Best(1, 0.1, "D", 1))
    assert Scores(path).best(None).score == 1  # the built-in beat has its own record


def test_a_damaged_scores_file_is_ignored(tmp_path):
    path = tmp_path / "scores.json"
    path.write_text("{ this is not json")
    s = Scores(path)
    assert s.best(None) is None
    assert s.record(None, Best(10, 0.5, "C", 5))  # and it recovers by writing a good file
    path.write_text('{"builtin": {"score": "oops"}}')
    assert Scores(path).best(None) is None


def test_unwritable_scores_location_does_not_raise(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert Scores(blocker / "sub" / "scores.json").record(None, Best(1, 1.0, "S", 1))
