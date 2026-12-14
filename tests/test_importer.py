import zipfile
from pathlib import Path

import pytest

from drumgame import importer
from drumgame.importer import ImportFailed, find_zips, has_charts, import_zip
from drumgame.library import scan


def make_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


CHART = b"#TITLE Test Song\n#BPM 120\n#00113: 0101\n"


def test_a_zip_with_one_folder_keeps_the_folders_name(tmp_path):
    z = make_zip(tmp_path / "pack.zip", {"My Song/a.dtx": CHART, "My Song/a.ogg": b"x"})
    r = import_zip(z, tmp_path / "songs")
    assert r.ok and [f.name for f in r.folders] == ["My Song"] and r.files == 2
    assert (tmp_path / "songs" / "My Song" / "a.dtx").read_bytes() == CHART
    assert [s.title for s in scan(tmp_path / "songs").songs] == ["Test Song"]  # the game finds it


def test_loose_files_go_in_a_folder_named_after_the_zip(tmp_path):
    z = make_zip(tmp_path / "Loose Song.zip", {"a.dtx": CHART, "sub/b.ogg": b"x"})
    r = import_zip(z, tmp_path / "songs")
    assert [f.name for f in r.folders] == ["Loose Song"]
    assert (tmp_path / "songs" / "Loose Song" / "sub" / "b.ogg").exists()


def test_a_second_import_never_overwrites(tmp_path):
    z = make_zip(tmp_path / "p.zip", {"S/a.dtx": CHART})
    import_zip(z, tmp_path / "songs")
    (tmp_path / "songs" / "S" / "a.dtx").write_bytes(b"edited")
    again = import_zip(z, tmp_path / "songs")
    assert not again.ok and again.skipped == ["S"]
    assert (tmp_path / "songs" / "S" / "a.dtx").read_bytes() == b"edited"
    assert "already" in again.summary()


def test_junk_files_are_left_out(tmp_path):
    z = make_zip(
        tmp_path / "p.zip", {"S/a.dtx": CHART, "__MACOSX/S/._a.dtx": b"j", "S/Thumbs.db": b"j"}
    )
    import_zip(z, tmp_path / "songs")
    assert sorted(p.name for p in (tmp_path / "songs" / "S").iterdir()) == ["a.dtx"]


@pytest.mark.parametrize("name", ["../evil.dtx", "/abs/evil.dtx", "S/../../evil.dtx"])
def test_paths_that_escape_are_refused_and_nothing_is_written(tmp_path, name):
    z = make_zip(tmp_path / "p.zip", {"S/a.dtx": CHART, name: b"x"})
    with pytest.raises(ImportFailed, match="outside"):
        import_zip(z, tmp_path / "songs")
    assert not (tmp_path / "evil.dtx").exists()
    songs = tmp_path / "songs"
    assert not songs.exists() or not any(songs.iterdir())


def test_a_zip_without_charts_or_not_a_zip_is_refused_cleanly(tmp_path):
    with pytest.raises(ImportFailed, match=r"no \.dtx"):
        import_zip(make_zip(tmp_path / "a.zip", {"readme.txt": b"hi"}), tmp_path / "songs")
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"this is not a zip")
    with pytest.raises(ImportFailed, match="not a readable zip"):
        import_zip(bad, tmp_path / "songs")
    with pytest.raises(ImportFailed):
        import_zip(tmp_path / "missing.zip", tmp_path / "songs")
    assert not (tmp_path / "songs").exists()  # refused before anything was created


def test_a_zip_that_claims_to_be_huge_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "MAX_UNPACKED", 5)
    z = make_zip(tmp_path / "p.zip", {"S/a.dtx": CHART})
    with pytest.raises(ImportFailed, match="too big"):
        import_zip(z, tmp_path / "songs")


def test_find_zips_lists_only_song_zips_newest_first(tmp_path):
    import os

    old = make_zip(tmp_path / "old.zip", {"S/a.dtx": CHART})
    new = make_zip(tmp_path / "new.zip", {"T/a.dtx": CHART})
    make_zip(tmp_path / "docs.zip", {"readme.txt": b"x"})  # not songs
    (tmp_path / "note.txt").write_text("x")
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    assert find_zips([tmp_path]) == [new, old]
    assert find_zips([tmp_path / "nowhere"]) == []
    assert has_charts(new) and not has_charts(tmp_path / "note.txt")


def test_the_summary_names_what_was_added(tmp_path):
    z = make_zip(tmp_path / "p.zip", {"One/a.dtx": CHART})
    assert import_zip(z, tmp_path / "songs").summary() == "Imported One."


# -- the screen ------------------------------------------------------------------


@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    import pygame

    pygame.display.init()
    pygame.font.init()
    yield pygame
    pygame.quit()


def make_screen(tmp_path, zips):
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.importer import ImportScreen

    return ImportScreen(open_display(800, 450, False), load_config(), tmp_path / "songs", zips)


def test_enter_imports_the_chosen_zip(pg, tmp_path):
    a = make_zip(tmp_path / "a.zip", {"A/a.dtx": CHART})
    b = make_zip(tmp_path / "b.zip", {"B/a.dtx": CHART})
    s = make_screen(tmp_path, [a, b])
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_DOWN, unicode="", mod=0))
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_RETURN, unicode="", mod=0))
    assert s.run(max_seconds=0.5) == 1
    assert (tmp_path / "songs" / "B").is_dir() and not (tmp_path / "songs" / "A").exists()


def test_dropping_a_zip_on_the_window_imports_it(pg, tmp_path):
    z = make_zip(tmp_path / "dropped.zip", {"D/a.dtx": CHART})
    s = make_screen(tmp_path, [])
    pg.event.post(pg.event.Event(pg.DROPFILE, file=str(z)))
    assert s.run(max_seconds=0.5) == 1
    assert z in s.zips  # it now shows in the list too


def test_dropping_something_else_or_a_bad_zip_says_so_and_adds_nothing(pg, tmp_path):
    bad = make_zip(tmp_path / "bad.zip", {"readme.txt": b"x"})
    s = make_screen(tmp_path, [])
    pg.event.post(pg.event.Event(pg.DROPFILE, file=str(tmp_path / "pic.png")))
    pg.event.post(pg.event.Event(pg.DROPFILE, file=str(bad)))
    assert s.run(max_seconds=0.5) == 0
    assert "no .dtx" in s.notice[0]


def test_clicks_choose_then_import_and_back_leaves(pg, tmp_path):
    a = make_zip(tmp_path / "a.zip", {"A/a.dtx": CHART})
    b = make_zip(tmp_path / "b.zip", {"B/a.dtx": CHART})
    s = make_screen(tmp_path, [a, b])
    s.draw(1.0)

    def click_on(tag, button=1):
        pos = s.zones.find(tag).center
        pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=pos, button=button))

    click_on(("zip", 1))
    s.run(max_seconds=0.3)
    assert s.row == 1 and s.imported == 0  # the first click only chooses
    s.draw(1.0)
    click_on(("zip", 1))
    s.run(max_seconds=0.3)
    assert s.imported == 1
    s.draw(1.0)
    click_on("back")
    assert s.run(max_seconds=5) == 1  # leaving reports how many were added in all


def test_the_screen_draws_with_and_without_zips(pg, tmp_path):
    z = make_zip(tmp_path / "a.zip", {"A/a.dtx": CHART})
    for zips in ([], [z]):
        s = make_screen(tmp_path, zips)
        s.say("Something happened.")
        s.draw(1.0)


def test_the_setup_page_offers_the_import():
    from drumgame.game.pages import PAGES

    item = PAGES["setup"].items[0]
    assert item.action == "import" and item.enabled


def test_the_command_line_import_reports(tmp_path, capsys):
    from drumgame import main

    z = make_zip(tmp_path / "p.zip", {"S/a.dtx": CHART})
    assert main.import_report(str(z), tmp_path / "songs") == "Imported S."
    assert "already" in main.import_report(str(z), tmp_path / "songs")
    assert main.import_report(str(tmp_path / "no.zip"), tmp_path / "songs").startswith(
        "could not import"
    )
    args = main.build_parser().parse_args(["--import", "a.zip", "--import", "b.zip"])
    assert args.import_zips == ["a.zip", "b.zip"]
