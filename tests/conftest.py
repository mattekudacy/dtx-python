"""Shared by every test file."""

import pytest


@pytest.fixture(autouse=True)
def _no_update_check(monkeypatch):
    """No test asks the real GitHub for the latest release."""
    from drumgame import updates

    def offline(*args, **kwargs):
        raise OSError("tests stay offline")

    monkeypatch.setattr(updates, "_urlopen", offline)


@pytest.fixture(autouse=True)
def _key_hints_showing():
    """The hints are one switch for the whole program: put it back between tests."""
    from drumgame.game import chrome

    chrome.set_hints(True)
    yield
    chrome.set_hints(True)


@pytest.fixture(autouse=True)
def _no_title_screen(request, monkeypatch):
    """Tests that open the main menu start on it. test_title.py is about the
    title screen, and shows it."""
    from drumgame.game.screens.title import TitleScreen

    if request.node.path.name != "test_title.py":
        monkeypatch.setattr(TitleScreen, "run", lambda self, max_seconds=None: True)
