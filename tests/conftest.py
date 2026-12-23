"""Shared by every test file."""

import pytest


@pytest.fixture(autouse=True)
def _key_hints_showing():
    """The hints are one switch for the whole program: put it back between tests."""
    from drumgame.game import chrome

    chrome.set_hints(True)
    yield
    chrome.set_hints(True)
