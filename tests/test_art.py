"""The SVG art kit: the loader and its cache, colour helpers, the templates, the
display text, key hints and the stage backdrop."""

from importlib import resources

import pytest

GRAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10"><defs>'
    '<linearGradient id="g" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="10">'
    '<stop offset="0" stop-color="#ff0000"/><stop offset="1" stop-color="#0000ff"/>'
    '</linearGradient></defs><rect width="10" height="10" fill="url(#g)"/></svg>'
)


@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    pygame.display.init()
    pygame.font.init()
    pygame.display.set_mode((320, 200))
    yield pygame
    pygame.quit()


# -- the loader -------------------------------------------------------------------


def test_render_draws_a_user_space_gradient_at_the_size_asked(pg):
    from drumgame.game import svg

    surf = svg.render(GRAD, (40, 100))
    assert surf.get_size() == (40, 100)
    top, bottom = surf.get_at((20, 2)), surf.get_at((20, 97))
    assert top.r > 200 and top.b < 60  # red at the top
    assert bottom.b > 200 and bottom.r < 60  # blue at the bottom


def test_render_caches_by_text_and_size(pg):
    from drumgame.game import svg

    svg.clear()
    before = svg.stats["rasterised"]
    a = svg.render(GRAD, (30, 30))
    b = svg.render(GRAD, (30, 30))
    assert a is b and svg.stats["rasterised"] == before + 1  # drawn once
    c = svg.render(GRAD, (31, 30))  # a resize draws again, once
    assert c is not a and c.get_size() == (31, 30)
    assert svg.stats["rasterised"] == before + 2
    svg.render(GRAD.replace("#ff0000", "#00ff00"), (30, 30))  # other art, other entry
    assert svg.stats["rasterised"] == before + 3


def test_the_cache_is_bounded(pg, monkeypatch):
    from drumgame.game import svg

    svg.clear()
    monkeypatch.setattr(svg, "CACHE_LIMIT", 5)
    for w in range(1, 12):
        svg.render(GRAD, (w, 4))
    assert len(svg._cache) == 5
    assert svg._key(GRAD, (11, 4)) in svg._cache  # the newest stay
    assert svg._key(GRAD, (1, 4)) not in svg._cache


def test_broken_svg_comes_back_transparent_not_as_an_error(pg):
    from drumgame.game import svg

    surf = svg.rasterise("this is not svg", (12, 7))
    assert surf.get_size() == (12, 7)
    assert surf.get_at((5, 3)).a == 0
    assert svg.render("<svg", (0, -3)).get_size() == (1, 1)  # sizes never go below 1


def test_recolor_swaps_key_colours_in_either_case():
    from drumgame.game import svg

    src = '<rect fill="#ff00ff"/><rect fill="#FF80FF"/><rect fill="#123456"/>'
    out = svg.recolor(src, {"#ff00ff": "#010203", "#ff80ff": "#040506"})
    assert out == '<rect fill="#010203"/><rect fill="#040506"/><rect fill="#123456"/>'


def test_every_asset_file_loads_and_draws_something(pg):
    from drumgame.game import svg

    folder = resources.files("drumgame").joinpath("assets/svg")
    names = sorted(p.name[:-4] for p in folder.iterdir() if p.name.endswith(".svg"))
    for name in ("drum", "cymbal", "hihat", "kick", "pedal", "emblem", "sparkle", "crowd"):
        assert name in names
    for name in names:
        w, h = svg.viewbox(svg.text_of(name))
        surf = svg.load(name, (round(w / 4), round(h / 4)))
        assert surf.get_bounding_rect().width > 0, name  # not blank


def test_viewbox_is_read_and_its_absence_is_an_error():
    from drumgame.game import svg

    assert svg.viewbox('<svg viewBox="0 0 160 32.5">') == (160.0, 32.5)
    with pytest.raises(ValueError):
        svg.viewbox("<svg>")


def test_icons_take_the_lane_colour(pg):
    from drumgame.game import art

    pink = art.icon_surface("drum", 60, 60, (235, 90, 165))
    blue = art.icon_surface("drum", 60, 60, (70, 170, 240))
    # the drum's side is drawn in the key colour: sample the shell
    p, b = pink.get_at((30, 48)), blue.get_at((30, 48))
    assert p.r > p.b and b.b > b.r


# -- colour helpers ------------------------------------------------------------------


def test_colour_helpers():
    from drumgame.game import art

    assert art.mix((0, 0, 0), (200, 100, 50), 0.5) == (100, 50, 25)
    assert art.mix((0, 0, 0), (255, 255, 255), 2.0) == (255, 255, 255)  # clamped
    assert art.shade((100, 100, 100), 0.0) == (100, 100, 100)
    assert art.shade((100, 100, 100), 1.0) == (255, 255, 255)
    assert art.shade((100, 100, 100), -1.0) == (0, 0, 0)
    lighter, darker = art.shade((100, 50, 20), 0.3), art.shade((100, 50, 20), -0.3)
    assert all(a > b for a, b in zip(lighter, darker, strict=True))
    assert art.hexc((255, 0, 16)) == "#ff0010"
    assert art.hexc((300, -5, 16)) == "#ff0010"
    assert art.contrast((255, 255, 255), (0, 0, 0)) == pytest.approx(21.0)
    assert art.contrast((50, 60, 70), (50, 60, 70)) == pytest.approx(1.0)
    assert art.luminance((255, 255, 255)) == pytest.approx(1.0)


def test_inset_points_move_every_corner_inward():
    from drumgame.game import art

    outer = art.chamfer(0, 0, 200, 100, 20, 8)
    assert len(outer) == 8
    inner = art.inset_points(outer, 10)
    xs, ys = [p[0] for p in inner], [p[1] for p in inner]
    assert min(xs) == pytest.approx(10, abs=0.5) and max(xs) == pytest.approx(190, abs=0.5)
    assert min(ys) == pytest.approx(10, abs=0.5) and max(ys) == pytest.approx(90, abs=0.5)
    shape = art.blade(0, 0, 300, 80, 20, 10)
    assert len(shape) == 6
    assert shape[1] == (300, 0) and shape[4] == (0, 80)  # leans right: top-right, bottom-left
    assert all(0 <= x <= 300 and 0 <= y <= 80 for x, y in shape)


# -- the templates ---------------------------------------------------------------------


def test_panels_are_dark_enough_for_white_text_from_top_to_bottom(pg):
    from drumgame.game import art, ui

    surf = pg.Surface((400, 300))
    surf.fill((255, 255, 255))  # the brightest thing that could be behind it
    rect = pg.Rect(20, 20, 300, 200)
    inner = art.panel(surf, rect, 1.0)
    assert rect.contains(inner) and inner.width < rect.width
    for y in (inner.top, inner.centery, inner.bottom - 1):
        ground = surf.get_at((inner.left + 8, y))[:3]
        assert art.contrast(ui.TEXT, ground) >= 7
        assert art.contrast(ui.TEXT_DIM, ground) >= 4.5
        assert art.contrast(ui.LABEL, ground) >= 4.5


def test_cards_are_light_enough_for_ink_and_framed_when_chosen(pg):
    from drumgame.game import art, chrome

    rect = pg.Rect(30, 30, 300, 60)
    plain, chosen = pg.Surface((360, 120)), pg.Surface((360, 120))
    art.card(plain, rect, 1.0)
    art.card(chosen, rect, 1.0, lit=True)
    outside = (rect.left - 3, rect.centery)
    assert plain.get_at(outside)[:3] == (0, 0, 0)
    r, _g, b = chosen.get_at(outside)[:3]
    assert r > 200 and b < 90  # the orange frame
    for y in (rect.top + 6, rect.centery, rect.bottom - 5):
        ground = plain.get_at((rect.left + 60, y))[:3]
        for on in (True, False):
            for strong in (True, False):
                assert art.contrast(chrome.row_ink(on, strong), ground) >= 4


def test_ink_on_a_colour_is_readable(pg):
    from drumgame.game import art

    assert art.ink_on(art.GOLD) == art.INK and art.ink_on(art.BLUE) == art.WHITE
    for color in art.BUTTON_COLORS.values():
        assert art.contrast(art.ink_on(color), color) >= 2.4  # big, heavy type only


def test_panels_are_rendered_at_their_exact_size_and_cached(pg):
    from drumgame.game import art

    art.clear_caches()
    a = art.panel_surface(333, 111, 1.0)
    assert a.get_size() == (333, 111)
    assert art.panel_surface(333, 111, 1.0) is a
    assert art.panel_surface(500, 111, 1.0).get_size() == (500, 111)


def test_buttons_glow_only_when_lit_and_take_their_colour(pg):
    from drumgame.game import art

    rect = pg.Rect(40, 40, 200, 60)
    lit, dull = pg.Surface((300, 160)), pg.Surface((300, 160))
    art.button(lit, rect, art.RED, 1.0, lit=True)
    art.button(dull, rect, art.RED, 1.0, lit=False)
    outside = (rect.centerx, rect.top - 6)
    assert sum(lit.get_at(outside)[:3]) > 0  # the glow spills out
    assert dull.get_at(outside)[:3] == (0, 0, 0)  # an unlit button stays in its rect
    body = lit.get_at((rect.centerx, rect.centery + 12))
    assert body.r > body.g + 60 and body.r > body.b + 60  # red
    green = pg.Surface((300, 160))
    art.button(green, rect, art.GREEN, 1.0, lit=True)
    g = green.get_at((rect.centerx, rect.centery + 12))
    assert g.g > g.r + 60


def test_medals_badges_stars_and_keycaps_render(pg):
    from drumgame.game import art

    medal = art.medal_surface(80, art.GOLD, 1.0)
    ring = medal.get_at((13, 48))
    assert ring.a == 255 and ring.r > 150 and ring.b < 120  # gold
    assert sum(medal.get_at((40, 40))[:3]) < 260  # dark where the letter goes
    assert medal.get_at((1, 1)).a == 0  # round
    on, off = art.star_surface(20, True, 1.0), art.star_surface(20, False, 1.0)
    assert sum(on.get_at((10, 11))[:3]) > sum(off.get_at((10, 11))[:3]) + 200
    assert art.badge_surface(80, 40, art.GOLD, 1.0).get_size() == (80, 40)
    assert art.keycap_surface(40, 24, 1.0).get_size() == (40, 24)


# -- display text ----------------------------------------------------------------------


def test_fancy_digits_are_tabular_and_leading_zeros_dim(pg):
    from drumgame.game import ui

    text = ui.Text(1.0)
    surf = pg.Surface((900, 300))
    ones = ui.fancy(text, surf, "1111", ui.SCORE, (0, 0), tabular=True)
    eights = ui.fancy(text, surf, "8888", ui.SCORE, (0, 150), tabular=True)
    assert ones.width == eights.width  # a changing score never shifts
    surf.fill((0, 0, 0))
    box = ui.fancy(text, surf, "0042", ui.SCORE, (20, 20), tabular=True, faint=2)
    cell = box.width // 4

    def brightest(x0: int) -> tuple[int, int, int]:
        best = (0, 0, 0)
        for x in range(x0, x0 + cell, 2):
            for y in range(box.top, box.bottom, 2):
                c = tuple(surf.get_at((x, y))[:3])
                if sum(c) > sum(best):
                    best = c
        return best

    dim, gold = brightest(box.left), brightest(box.left + 3 * cell)
    assert gold[0] > gold[2] + 80  # warm gold
    assert abs(dim[0] - dim[2]) < 50 and sum(dim) < sum(gold)  # neutral, darker


def test_fancy_anchors_and_caches(pg):
    from drumgame.game import ui

    text = ui.Text(1.0)
    surf = pg.Surface((600, 300))
    r = ui.fancy(text, surf, "COMBO", ui.TITLE, (300, 150), anchor="center")
    assert r.center == (300, 150)
    parts = len(text._fancy)
    ui.fancy(text, surf, "COMBO", ui.TITLE, (10, 10))
    assert len(text._fancy) == parts  # drawn from the cache
    glow = ui.fancy(text, surf, "42", ui.VALUE, (10, 200), glow=(255, 150, 40))
    assert glow.width > 0


def test_fill_from_and_cjk_check(pg):
    from drumgame.game import ui

    fill = ui.fill_from((40, 140, 255))
    assert fill[0][0] == 0.0 and fill[-1][0] == 1.0
    assert sum(fill[0][1]) > sum(fill[2][1])  # light top, darker middle
    text = ui.Text(1.0)
    assert text.has_cjk() == (ui.cjk_font_path() is not None)


def test_text_width_and_fit_are_remembered(pg):
    from drumgame.game import ui

    text = ui.Text(1.0)
    w = text.width("Hello", ui.BODY)
    assert w == text.font(ui.BODY).size("Hello")[0]
    short = text.fit("a long line of words " * 5, ui.BODY, 120)
    assert short.endswith("...") and text.width(short, ui.BODY) <= 120
    assert text.fit("a long line of words " * 5, ui.BODY, 120) is short
    assert text.fit("ok", ui.BODY, 500) == "ok"


# -- key hints ---------------------------------------------------------------------


def test_hints_split_into_keys_and_actions():
    from drumgame.game import chrome

    assert chrome.hint_segments("Up Down choose    Enter open    Esc back") == [
        ("Up Down", "choose"), ("Enter", "open"), ("Esc", "back")
    ]  # fmt: skip
    assert chrome.split_hint("Left Right difficulty") == ("Left Right", "difficulty")
    assert chrome.split_hint("[ ] speed") == ("[ ]", "speed")
    assert chrome.split_hint("W practise bars 4-5") == ("W", "practise bars 4-5")
    assert chrome.split_hint("type to search") == ("", "type to search")
    assert chrome.split_hint("Enter") == ("Enter", "")


def test_key_hints_drop_what_does_not_fit(pg):
    from drumgame.game import chrome, ui

    text = ui.Text(1.0)
    hints = "Up Down choose    Enter open    Esc back"
    full = chrome.hints_width(text, hints)
    two = chrome.hints_width(text, "Up Down choose    Enter open")
    assert 0 < two < full

    def drawn_columns(surf):
        cols = [x for x in range(surf.get_width())
                if any(surf.get_at((x, y))[:3] != (0, 0, 0) for y in range(0, 60, 3))]  # fmt: skip
        return min(cols), max(cols)

    surf = pg.Surface((800, 60))
    chrome.key_hints(surf, text, hints, (0, 30), two + 2)  # only two fit
    left, right = drawn_columns(surf)
    assert right <= two + 2 and right - left > two // 2
    surf.fill((0, 0, 0))
    chrome.key_hints(surf, text, hints, (790, 30), 800, align="right")
    left, right = drawn_columns(surf)
    assert right <= 790 and right - left > full // 2


# -- the stage ------------------------------------------------------------------------


def test_the_backdrop_still_frame_never_changes_and_the_lights_sweep(pg):
    from drumgame.game import theme

    size = (480, 270)
    bd = theme.Backdrop(size)
    frames = []
    for t in (0.0, 1.0, 9.0, 0.0):
        surf = pg.Surface(size)
        bd.draw(surf, t)
        frames.append(pg.image.tobytes(surf, "RGB"))
    assert frames[0] == frames[3]  # the still frame (reduced motion, play) is still
    assert len({frames[0], frames[1], frames[2]}) == 3  # the lights sweep
    # one whole turn later the lights are back where they were
    assert theme.beam_palette(0.0) == theme.beam_palette(1.0)


def test_the_calm_backdrop_turns_the_lights_down(pg):
    from drumgame.game import theme

    size = (480, 270)
    loud, calm = pg.Surface(size), pg.Surface(size)
    theme.Backdrop(size).draw(loud, 0.0)
    theme.Backdrop(size, calm=True).draw(calm, 0.0)

    def brightness(surf) -> float:
        return sum(pg.transform.average_color(surf)[:3])

    assert brightness(calm) < 0.8 * brightness(loud)
    assert len(theme.CALM) == len(theme.BEAMS)


@pytest.mark.parametrize("size", [(800, 450), (333, 101), (64, 64)])
def test_the_lights_fill_any_size(pg, size):
    from drumgame.game import theme

    index = theme.beam_index(*size)
    assert index.shape == size and index.dtype == "uint8"
    assert index.max() - index.min() > 60


def test_the_bundled_mascot_is_cut_out_of_its_background(pg):
    from drumgame.game import art

    pg.display.set_mode((100, 100))
    picture = art.mascot_surface(500, 460)
    assert picture is not None
    w, h = picture.get_size()
    # open air in the corners, beside the head and under the arms; solid on her
    for x, y in ((0.01, 0.01), (0.99, 0.01), (0.5, 0.03), (0.05, 0.9), (0.95, 0.9)):
        assert picture.get_at((int(w * x), int(h * y))).a == 0, (x, y)
    for x, y in ((0.55, 0.3), (0.56, 0.75)):
        assert picture.get_at((int(w * x), int(h * y))).a > 250, (x, y)


def test_the_mascot_steps_out_of_the_poster(pg):
    from drumgame.game import art

    pg.display.set_mode((100, 100))
    poster = art.mascot_poster(300, 300, 1.0)
    assert poster.get_size() == (300, 300)
    assert poster.get_at((2, 2)).a == 0
    r, _g, b = poster.get_at((60, 240))[:3]
    assert r > 200 and b < 90  # the orange slab beside her
    assert art.mascot_poster(10, 10, 1.0) is None  # no room, no picture


def test_the_drumstick_has_its_tip_where_the_mouse_points(pg):
    from drumgame.game import art, pointer

    pg.display.set_mode((100, 100))
    side = art.STICK_BOX * 2
    tip = [round(v * 2) for v in art.STICK_TIP]
    for angle in (pointer.REST_DEG, pointer.STRIKE_DEG):
        stick = art.stick_surface(side, angle)
        r, g, b, a = stick.get_at((tip[0] + 8, tip[1] + 8))
        assert a == 255 and r > g > b  # wood right at the point
        # nothing is cut off at the picture's edge
        assert stick.get_bounding_rect().right < side and stick.get_bounding_rect().bottom < side
    rest, strike = (art.stick_surface(side, a) for a in (pointer.REST_DEG, pointer.STRIKE_DEG))
    assert pg.image.tobytes(rest, "RGBA") != pg.image.tobytes(strike, "RGBA")
