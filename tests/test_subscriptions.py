"""Tests for the list of subscribers in SQLite."""

from pathlib import Path

import pytest

from python_scripts import subscriptions


@pytest.fixture(autouse=True)
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every test its own empty database file."""
    monkeypatch.setattr(subscriptions, "DB_PATH", str(tmp_path / "subscriptions.db"))
    subscriptions.init_db()


def test_add_twice_keeps_one_row() -> None:
    """A second /start does not add the chat again."""
    subscriptions.add_subscriber(1)
    subscriptions.add_subscriber(1)
    subscriptions.add_subscriber(-100)
    assert sorted(subscriptions.get_all_subscribers()) == [-100, 1]


def test_remove() -> None:
    """Only the given chat is removed; an unknown chat is not an error."""
    subscriptions.add_subscriber(1)
    subscriptions.add_subscriber(2)
    subscriptions.remove_subscriber(1)
    subscriptions.remove_subscriber(3)
    assert subscriptions.get_all_subscribers() == [2]


def test_restart_keeps_subscribers() -> None:
    """The bot calls init_db at every start; the rows must stay."""
    subscriptions.add_subscriber(1)
    subscriptions.init_db()
    assert subscriptions.get_all_subscribers() == [1]
