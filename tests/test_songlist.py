from pathlib import Path

import pytest

from drumgame.library import ChartEntry, SongEntry, demo_song, scan
from drumgame.songlist import (
    SORT_MODES,
    filter_songs,
    level_text,
    matches,
    next_sort,
    sort_songs,
    stars,
)


def song(title, artist="", bpm=None, folder=Path("/x")):
    return SongEntry(
        title, artist, (ChartEntry("Easy", Path(f"/x/{title}.dtx")),), folder, None, None, bpm
    )


LIB = [
    song("Banana", "Zed", 90),
    song("apple", "Yan", 150),
    song("Cherry", "", None),
    song("紅蓮華", "LiSA", 135),
]


def titles(songs):
    return [s.title for s in songs]


def test_search_matches_every_word_in_title_or_artist_ignoring_case():
    assert matches(LIB[0], "")
    assert matches(LIB[0], "BAN")
    assert matches(LIB[0], "zed")  # artist
    assert matches(LIB[0], "zed nan")  # words may come from either, in any order
    assert not matches(LIB[0], "banana cherry")
    assert matches(LIB[3], "紅蓮")  # Japanese works
    assert matches(LIB[3], "lisa")
    assert titles(filter_songs(LIB, "an")) == ["Banana", "apple"]  # Banana, and Yan's apple
    assert filter_songs(LIB, "   ") == LIB  # blank is no search


def test_each_sort_mode_orders_and_puts_missing_values_last():
    best = {"Cherry": 900, "apple": 100}.get
    by = lambda mode: titles(sort_songs(LIB, mode, lambda s: best(s.title)))  # noqa: E731
    assert by("Title") == ["apple", "Banana", "Cherry", "紅蓮華"]  # case-insensitive
    assert by("Artist") == ["紅蓮華", "apple", "Banana", "Cherry"]  # LiSA, Yan, Zed, none last
    assert by("BPM") == ["Banana", "紅蓮華", "apple", "Cherry"]  # 90, 135, 150, none last
    assert by("Best") == ["Cherry", "apple", "Banana", "紅蓮華"]  # 900, 100, then unplayed by title


def test_the_built_in_beat_stays_first_in_every_sort():
    songs = [song("Zebra"), demo_song(), song("Aardvark")]
    for mode in SORT_MODES:
        assert sort_songs(songs, mode, lambda s: None)[0].title == "Rock Beat"


def test_sorting_does_not_change_its_input_and_rejects_unknown_modes():
    original = list(LIB)
    sort_songs(LIB, "Title", lambda s: None)
    assert original == LIB
    with pytest.raises(ValueError):
        sort_songs(LIB, "Colour", lambda s: None)


def test_next_sort_walks_the_modes_and_wraps():
    seen, mode = [], SORT_MODES[0]
    for _ in range(len(SORT_MODES) + 1):
        seen.append(mode)
        mode = next_sort(mode)
    assert seen[:-1] == list(SORT_MODES) and seen[-1] == SORT_MODES[0]


@pytest.mark.parametrize(
    "level, expected",
    [
        (None, None),
        (0, 0),
        (4, 0),
        (5, 1),
        (25, 3),
        (35, 4),
        (54, 5),
        (82, 8),
        (100, 10),
        (250, 10),
        (-5, 0),
    ],
)
def test_stars_round_halves_up_and_clamp(level, expected):
    assert stars(level) == expected


def test_level_text():
    assert level_text(None) == "" and level_text(54) == "5.4" and level_text(100) == "10.0"


def test_charts_carry_their_dlevel_from_a_set_def_and_from_loose_files(tmp_path):
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "set.def").write_text(
        "#TITLE: S\n#L1LABEL: Easy\n#L1FILE: a.dtx\n#L2LABEL: Hard\n#L2FILE: b.dtx\n"
    )
    (pack / "a.dtx").write_text("#TITLE: S\n#BPM: 120\n#DLEVEL: 25\n#00013: 01\n")
    (pack / "b.dtx").write_text("#TITLE: S\n#BPM: 120\n#DLEVEL: 82 ;note\n#00013: 01\n")
    (tmp_path / "loose-a.dtx").write_text("#TITLE: L\n#DLEVEL: 40\n#00013: 01\n")
    (tmp_path / "loose-b.dtx").write_text("#TITLE: L\n#DLEVEL: nonsense\n#00013: 01\n")
    (tmp_path / "loose-c.dtx").write_text("#TITLE: L\n#00013: 01\n")
    songs = {s.title: s for s in scan(tmp_path).songs}
    assert [(c.label, c.level) for c in songs["S"].charts] == [("Easy", 25), ("Hard", 82)]
    assert [c.level for c in songs["L"].charts] == [40, None, None]  # bad or missing is None


def test_real_gurenge_levels_if_present():
    root = Path(__file__).resolve().parent.parent / "songs"
    if not (root / "198 - Gurenge" / "set.def").is_file():
        pytest.skip("the Gurenge pack is not in songs/")
    (g,) = [s for s in scan(root).songs if "198" in str(s.folder)]
    assert {c.label: c.level for c in g.charts} == {
        "Basic": 25, "Advanced": 54, "Extreme": 74, "Master": 82, "No LoFi": 68,
    }  # fmt: skip
    assert [stars(c.level) for c in g.charts if c.label == "Basic"] == [3]  # 2.5 rounds up


# -- drawing pieces ---------------------------------------------------------------


@pytest.fixture
def pg(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import pygame

    pygame.display.init()
    pygame.font.init()
    yield pygame
    pygame.quit()


def test_stars_draw_the_right_number_lit(pg):
    from drumgame.game.song_view import draw_stars

    surf = pg.Surface((200, 30))
    left = draw_stars(surf, 190, 15, 6, 3)
    assert left < 190 - 10 * 12
    # sampled from the right: the last stars are the unlit ones, the first three are lit
    centres = [surf.get_at((190 - 6 - i * 15, 15))[:3] for i in range(10)]
    lit = [c[0] > 180 and c[1] > 120 and c[2] < 120 for c in centres]  # gold
    assert lit == [False] * 7 + [True] * 3
    assert all(sum(c) < 250 for c in centres[:7])  # unlit stars are dark
    assert draw_stars(surf, 190, 15, 6, 0) == left  # same width however many are lit


def test_cards_tabs_and_buttons_draw_in_every_state(pg):
    from drumgame.game import art, song_view, ui

    text = ui.Text(1.0)
    surf = pg.Surface((900, 500))
    thumb = pg.Surface((40, 40))
    base = dict(
        artist="Someone",
        thumb=thumb,
        diff_label="Hard",
        diff_index=2,
        cleared=True,
    )
    for chosen in (False, True):
        song_view_kwargs = {**base, "chosen": chosen}
        song_view.draw_card(
            surf, text, pg.Rect(20, 20, 700, 72), title="A title", **song_view_kwargs
        )
    # no artist, no art, a very long title, CJK
    song_view.draw_card(
        surf,
        text,
        pg.Rect(20, 100, 300, 72),
        title="x" * 200,
        artist="",
        thumb=None,
        diff_label="Demo",
        diff_index=0,
        cleared=False,
        chosen=True,
    )
    song_view.draw_card(
        surf,
        text,
        pg.Rect(20, 180, 700, 72),
        title="紅蓮華",
        artist="LiSA",
        thumb=None,
        diff_label="Extreme",
        diff_index=7,
        cleared=False,
        chosen=False,
    )
    for active in (True, False):
        song_view.draw_difficulty(
            surf, text, pg.Rect(40, 300, 420, 46), "Extreme", song_view.diff_color(3), active, 90,
            "S  98.1%" if active else "",
        )  # fmt: skip
    for query in ("", "a long search that has to be shortened to fit " * 3):
        song_view.draw_search(
            surf,
            text,
            pg.Rect(20, 360, 400, 44),
            query,
            "Type to search",
            "3 / 9",
            0.1 if query else 0.6,
        )
    tabs = song_view.draw_sort(surf, text, pg.Rect(440, 360, 420, 36), "Artist")
    assert set(tabs) == {"Title", "Artist", "BPM", "Best", "Favourite", "Tab"}
    assert tabs["Title"].left < tabs["Artist"].left < tabs["BPM"].left < tabs["Tab"].left
    song_view.draw_start(surf, text, pg.Rect(600, 420, 250, 70), 0.3)
    assert song_view.diff_color(0) == song_view.diff_color(
        len(song_view.DIFF_COLORS)
    )  # colours wrap
    assert set(song_view.DIFF_COLORS) <= set(art.BUTTON_COLORS.values())  # the arcade colours
    # a familiar name keeps its colour wherever it sits in the list
    assert song_view.diff_color(0, "Hard") == song_view.diff_color(3, " hard ") == art.ORANGE
    assert song_view.diff_color(2, "Master") == art.PURPLE
    assert song_view.diff_color(1, "Something else") == song_view.diff_color(1)
    assert song_view.level_text(71) == "7.1" and song_view.level_text(None) == "--"
    song_view.draw_card(surf, text, pg.Rect(20, 20, 260, 40), title="Tiny", artist="A",
                        thumb=None, diff_label="Easy", diff_index=0, cleared=True, chosen=True, level=30)  # fmt: skip
    song_view.level_box(surf, text, pg.Rect(20, 300, 120, 70), 48, art.BLUE, 60, "NORMAL")
    for letter in ("S", "A", "-"):
        song_view.draw_medal(surf, text, (100, 100), 90, letter)
