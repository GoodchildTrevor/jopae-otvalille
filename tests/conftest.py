"""Shared test setup: fake settings, no .env file and no network."""

import os
import socket

import dotenv
import pytest

# etl.py and jopae_tg_bot.py read their settings when they are imported. A real .env may lie
# in the project folder, so it is switched off here, before the first import of the bot.
dotenv.load_dotenv = lambda *args, **kwargs: False
os.environ.update(
    {
        "JOPAE_BOT": "123456:fake-bot-token",
        "OPEN_WEATHER": "fake-weather-key",
        "AMBEE": "fake-pollen-key",
        "LAT": "10.0",
        "LON": "20.0",
        "TIMEZONE": "Asia/Yekaterinburg",
    }
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail a test that tries to reach a real server."""

    def refuse(host: str, *args: object, **kwargs: object) -> None:
        """Replace the name lookup that every connection starts with."""
        pytest.fail(f"a test tried to connect to {host}")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
