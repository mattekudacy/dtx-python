import pytest

from drumgame import features


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").touch()
    monkeypatch.setattr(features, "ROOT", tmp_path)
    return tmp_path


def test_a_release_has_the_shipped_switches(checkout):
    assert features.enabled("title_screen")


def test_dotenv_turns_one_off(checkout):
    (checkout / ".env").write_text("# mine\nDRUMGAME_TITLE_SCREEN='0'\n")
    assert not features.enabled("title_screen")


def test_the_environment_beats_dotenv(checkout, monkeypatch):
    (checkout / ".env").write_text("DRUMGAME_TITLE_SCREEN=0\n")
    monkeypatch.setenv("DRUMGAME_TITLE_SCREEN", "on")
    assert features.enabled("title_screen")


def test_nonsense_is_ignored(checkout, monkeypatch):
    monkeypatch.setenv("DRUMGAME_TITLE_SCREEN", "maybe")
    assert features.enabled("title_screen")


def test_an_installed_game_reads_no_dotenv(checkout):
    (checkout / ".env").write_text("DRUMGAME_TITLE_SCREEN=0\n")
    (checkout / "pyproject.toml").unlink()
    assert features.enabled("title_screen")


def test_the_menu_comes_straight_up_when_the_title_is_off(monkeypatch):
    from drumgame.main import show_title

    monkeypatch.setenv("DRUMGAME_TITLE_SCREEN", "0")
    assert show_title(None, None)
