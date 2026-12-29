"""The Furukon source, with a stand-in for the network. No pygame."""

from __future__ import annotations

import io
import json
import os
import threading
import zipfile

import pytest

from drumgame.chart.importers.dtx import import_dtx
from drumgame.importer import import_zip
from drumgame.sources import furukon

COLUMNS = [
    "Title", "Directory", "Link", "L1Label", "L1Artist", "L1Comment", "L1Dlevel", "L1Banner",
    "L1Preview", "L2Label", "L2Dlevel",
]  # fmt: skip


def sheet(*rows: dict) -> str:
    table = {
        "cols": [{"label": c} for c in COLUMNS],
        "rows": [{"c": [{"v": r[c]} if c in r else None for c in COLUMNS]} for r in rows],
    }
    return f"/*O_o*/\ngoogle.visualization.Query.setResponse({json.dumps({'table': table})});"


def row(n: int, title: str = "Song", **extra) -> dict:
    return {
        "Title": title,
        "Directory": f"{n:03d} - {title}",
        "Link": f"https://drive.google.com/file/d/ID_{n}/view?usp=sharing",
        "L1Label": "Basic",
        "L1Artist": "Someone",
        "L1Dlevel": 21.0,
        "L1Banner": "banner.png",
        "L1Preview": "preview.ogg",
        **extra,
    }


def zipped(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return out.getvalue()


PACK = zipped({"001 - Song/a.dtx": b"#TITLE: Song\n#BPM: 120\n#00013: 01\n"})


class Reply(io.BytesIO):
    def __init__(self, data: bytes, headers: dict | None = None) -> None:
        super().__init__(data)
        self.headers = headers if headers is not None else {"Content-Length": str(len(data))}


def web(data: bytes, headers: dict | None = None, seen: list | None = None):
    def opener(request, timeout):
        if seen is not None:
            seen.append(request)
        return Reply(data, headers)

    return opener


def offline(request, timeout):
    raise OSError("no network")


def song(**extra) -> furukon.Song:
    return furukon.parse_catalog(sheet(row(1, **extra)))[0]


def test_catalogue_is_newest_first_with_levels_and_art():
    songs = furukon.parse_catalog(
        sheet(
            row(1, "Old", L1Comment="An anime OP", L1Dlevel=580.0, L2Label="Extreme", L2Dlevel=7.4),
            row(2, "New"),
        )
    )
    assert [s.title for s in songs] == ["New", "Old"]
    old = songs[1]
    assert old.levels == (("Basic", 58), ("Extreme", 74))
    assert (old.artist, old.comment, old.number, old.drive_id) == (
        "Someone", "An anime OP", "001", "ID_1",
    )  # fmt: skip
    assert old.art_url(old.banner) == "https://dtx.furukon.com/uploads/001%20-%20Old/banner.png"
    assert old.art_url("") == ""


def test_rows_without_a_drive_link_are_left_out():
    text = sheet(row(1), row(2, Link="https://example.com/x.zip"), row(3, Link=""))
    assert [s.drive_id for s in furukon.parse_catalog(text)] == ["ID_1"]


@pytest.mark.parametrize("text", ["", "<html>sign in</html>", "{}", sheet()])
def test_a_broken_or_empty_catalogue_is_an_error(text):
    with pytest.raises(furukon.SourceError):
        furukon.parse_catalog(text)


def test_search_wants_every_word():
    songs = furukon.parse_catalog(sheet(row(1, "Blue Sky"), row(2, "Red Sky")))
    assert [s.title for s in furukon.search(songs, "sky blue")] == ["Blue Sky"]
    assert [s.title for s in furukon.search(songs, "002")] == ["Red Sky"]
    assert len(furukon.search(songs, "  ")) == 2


def test_the_catalogue_is_kept_for_next_time(tmp_path):
    assert furukon.cached_catalog(tmp_path) == []
    seen: list = []
    text = sheet(row(1)).encode()
    fresh = furukon.refresh_catalog(tmp_path, web(text, seen=seen))
    assert furukon.cached_catalog(tmp_path) == fresh
    assert seen[0].get_header("User-agent") == furukon.USER_AGENT


def test_fetch_reports_trouble(tmp_path):
    with pytest.raises(furukon.SourceError, match="could not reach"):
        furukon.fetch("https://x.test/a", opener=offline)
    with pytest.raises(furukon.SourceError, match="bigger"):
        furukon.fetch("https://x.test/a", 3, web(b"12345"))


def test_install_unpacks_records_and_cleans_up(tmp_path):
    songs, data = tmp_path / "songs", tmp_path / "data"
    progress: list = []
    s = song()
    record = furukon.load_record(data)
    assert not furukon.installed(s, songs, record)
    result = furukon.install(
        s, songs, lambda *a: progress.append(a), record_dir=data, opener=web(PACK)
    )
    assert [f.name for f in result.folders] == ["001 - Song"]
    assert progress[-1] == (len(PACK), len(PACK))
    assert sorted(p.name for p in songs.iterdir()) == ["001 - Song"]
    record = furukon.load_record(data)
    assert record["songs"] == {"ID_1": ["001 - Song"]}
    assert furukon.installed(s, songs, record)


@pytest.mark.parametrize(
    ("opener", "words"),
    [
        (web(b"<!DOCTYPE html>quota exceeded"), "would not hand over"),
        (web(PACK, {"Content-Length": str(len(PACK) + 1)}), "part way"),
        (web(b"", {}), "part way"),
        (web(PACK, {"Content-Length": str(furukon.MAX_DOWNLOAD + 1)}), "too big"),
        (web(zipped({"readme.txt": b"no charts"})), "no .dtx charts"),
        (offline, "download failed"),
    ],
)
def test_a_failed_download_leaves_nothing_behind(tmp_path, opener, words):
    with pytest.raises(furukon.SourceError, match=words):
        furukon.install(song(), tmp_path / "songs", record_dir=tmp_path, opener=opener)
    assert list((tmp_path / "songs").iterdir()) == []


def test_cancelling_stops_and_cleans_up(tmp_path):
    with pytest.raises(furukon.Cancelled):
        furukon.install(
            song(), tmp_path / "songs", cancelled=lambda: True, record_dir=tmp_path,
            opener=web(PACK),
        )  # fmt: skip
    assert list((tmp_path / "songs").iterdir()) == []


def test_a_damaged_record_is_treated_as_empty(tmp_path):
    (tmp_path / "downloads.json").write_text("[1, 2")
    assert furukon.load_record(tmp_path) == {"agreed": False, "songs": {}}


def test_reading_the_record_while_it_is_saved_never_comes_back_empty(tmp_path):
    record = {"agreed": True, "songs": {f"ID_{i}": ["a song"] for i in range(200)}}
    furukon.save_record(record, tmp_path)
    stop = threading.Event()

    def keep_saving() -> None:
        while not stop.is_set():
            furukon.save_record(record, tmp_path)

    writer = threading.Thread(target=keep_saving)
    writer.start()
    try:
        assert all(furukon.load_record(tmp_path)["agreed"] for _ in range(2000))
    finally:
        stop.set()
        writer.join()


def test_a_save_that_fails_leaves_the_old_record(tmp_path, monkeypatch):
    furukon.save_record({"agreed": True, "songs": {}}, tmp_path)

    def disk_full(*args: object) -> None:
        raise OSError("no space left on device")

    monkeypatch.setattr(furukon.os, "replace", disk_full)
    furukon.save_record({"agreed": False, "songs": {}}, tmp_path)
    assert furukon.load_record(tmp_path)["agreed"]
    assert [p.name for p in tmp_path.iterdir()] == ["downloads.json"]  # nothing left over


# -- what real packs from the site needed -------------------------------------


def test_japanese_file_names_without_the_utf8_flag(tmp_path):
    # Store a placeholder name, then put cp932 bytes over it, as a Japanese zip tool would.
    raw = "曲.ogg".encode("cp932")
    stand_in = b"q" * len(raw)
    data = zipped({"p/a.dtx": b"#BPM: 120\n", f"p/{stand_in.decode()}": b"x"})
    (tmp_path / "j.zip").write_bytes(data.replace(stand_in, raw))
    result = import_zip(tmp_path / "j.zip", tmp_path / "songs")
    assert (result.folders[0] / "曲.ogg").is_file()


def chart(tmp_path, size: int, body: str = "#00061: 0001\n"):
    (tmp_path / "song.wav").write_bytes(b"\0" * size)
    (tmp_path / "tick.wav").write_bytes(b"\0" * 10)
    path = tmp_path / "a.dtx"
    path.write_text(
        "#BPM: 120\n#WAV01: song.wav\n#WAV02: tick.wav\n#00013: 01\n#00062: 02\n" + body
    )
    return import_dtx(path).chart


def test_a_song_on_an_effect_channel_is_the_backing_track(tmp_path):
    audio = chart(tmp_path, 600_000).audio
    assert audio is not None and audio.file == "song.wav"
    assert audio.offset_ms == pytest.approx(1000.0)


def test_small_effects_are_not_taken_for_a_song(tmp_path):
    assert chart(tmp_path, 1000).audio is None


def test_sorting_the_catalogue():
    songs = furukon.parse_catalog(
        sheet(
            row(1, "b", L1Artist="Zed", L1Dlevel=80.0),
            row(2, "c", L1Artist="", L1Dlevel=0),
            row(3, "a", L1Artist="Amy", L1Dlevel=20.0),
        )
    )

    def order(mode):
        return "".join(s.title for s in furukon.sort(songs, mode))

    assert [order(m) for m in furukon.SORT_MODES] == ["acb", "abc", "abc", "abc"]


# -- with and without the video ----------------------------------------------

VIDEO_PACK = zipped(
    {
        "001 - Song/a.dtx": b"#TITLE: Song\n#BPM: 120\n#00013: 01\n",
        "001 - Song/bg.mp4": os.urandom(300_000),
        "001 - Song/s.ogg": os.urandom(2000),
    }
)


def ranged(data: bytes, seen: list | None = None):
    """A host that honours Range requests."""

    def opener(request, timeout):
        wanted = request.get_header("Range")
        if wanted is None:
            return Reply(data)
        first, last = wanted.removeprefix("bytes=").split("-")
        a = max(0, len(data) - int(last)) if not first else int(first)
        b = len(data) - 1 if not first else min(int(last), len(data) - 1)
        if seen is not None:
            seen.append((a, b))
        return Reply(data[a : b + 1], {"Content-Range": f"bytes {a}-{b}/{len(data)}"})

    return opener


def test_the_list_of_files_tells_how_much_is_video(monkeypatch):
    monkeypatch.setattr(furukon, "TAIL", 1000)
    found = furukon.contents_of(song(), ranged(VIDEO_PACK))
    assert found.total == len(VIDEO_PACK)
    assert found.video == pytest.approx(300_000, abs=500)
    assert found.lean == found.total - found.video
    assert furukon.contents_of(song(), offline) == furukon.Contents(0)
    assert furukon.contents_of(song(), web(PACK)) == furukon.Contents(0)  # no ranges


def test_downloading_without_video_never_fetches_it(tmp_path, monkeypatch):
    monkeypatch.setattr(furukon, "TAIL", 1000)
    monkeypatch.setattr(furukon, "CHUNK", 1000)
    seen: list = []
    progress: list = []
    result = furukon.install(
        song(), tmp_path / "songs", lambda *a: progress.append(a), record_dir=tmp_path,
        opener=ranged(VIDEO_PACK, seen), video=False,
    )  # fmt: skip
    assert sorted(p.name for p in result.folders[0].iterdir()) == ["a.dtx", "s.ogg"]
    assert sum(b - a + 1 for a, b in seen) < 20_000
    assert progress[-1][0] == progress[-1][1] > 2000


def test_with_video_takes_everything(tmp_path):
    result = furukon.install(
        song(), tmp_path / "songs", record_dir=tmp_path, opener=ranged(VIDEO_PACK)
    )
    assert (result.folders[0] / "bg.mp4").stat().st_size == 300_000


@pytest.mark.parametrize("opener", [ranged(PACK), web(PACK)])
def test_without_video_falls_back_to_the_whole_file(tmp_path, opener):
    result = furukon.install(
        song(), tmp_path / "songs", record_dir=tmp_path, opener=opener, video=False
    )
    assert [f.name for f in result.folders] == ["001 - Song"]


def test_without_ranges_the_video_is_dropped_after_downloading(tmp_path):
    result = furukon.install(
        song(), tmp_path / "songs", record_dir=tmp_path, opener=web(VIDEO_PACK), video=False
    )
    assert not (result.folders[0] / "bg.mp4").exists()
