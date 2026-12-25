"""Tests for the data sources, with faked replies."""

import http.client
import io
import json
from typing import Callable, Optional

import pytest
import requests

from python_scripts import etl
from python_scripts.config.consts import REQUEST_TIMEOUT_SECONDS

WEATHER = {
    "weather": [{"description": "ясно"}],
    "wind": {"deg": 350, "speed": 3},
    "main": {"feels_like": 5, "pressure": 1020, "grnd_level": 1000},
}
POLLEN = {
    "data": [
        {
            "Risk": {"grass_pollen": "Low", "tree_pollen": "High", "weed_pollen": "Low"},
            "Count": {"grass_pollen": 1, "tree_pollen": 2, "weed_pollen": 3},
            "Species": {"Tree": {"Birch": 4, "Oak": 5}},
        }
    ]
}


def fake_get(monkeypatch: pytest.MonkeyPatch, payload: object, status: int = 200) -> None:
    """Make ``requests.get`` return one reply.

    :param monkeypatch: Fixture that puts the fake in place.
    :param payload: Body of the reply, sent as JSON.
    :param status: HTTP status of the reply.
    """
    response = requests.Response()
    response.status_code = status
    response.raw = io.BytesIO(json.dumps(payload).encode())
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)


def break_get(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``requests.get`` fail the way it does without a network.

    :param monkeypatch: Fixture that puts the fake in place.
    """

    def fail(url: str, params: Optional[dict] = None, **kwargs: object) -> None:
        """Raise an error whose text holds the full address, as the real one does."""
        full_url = requests.Request("GET", url, params=params).prepare().url
        raise requests.ConnectionError(f"Max retries exceeded with url: {full_url}")

    monkeypatch.setattr(requests, "get", fail)


class FakeConnection:
    """Stand-in for ``http.client.HTTPSConnection`` with one prepared reply."""

    status = 200
    reason = "OK"
    body = b""
    error: Optional[Exception] = None

    def __init__(self, host: str, **kwargs: object) -> None:
        """Accept what the real class accepts."""

    def request(self, *args: object, **kwargs: object) -> None:
        """Fail when the test asks for a network error."""
        if self.error:
            raise self.error

    def getresponse(self) -> "FakeConnection":
        """Return the reply: this object plays both roles."""
        return self

    def read(self) -> bytes:
        """Return the body of the reply."""
        return self.body

    def close(self) -> None:
        """Do nothing: there is no socket."""


def fake_connection(monkeypatch: pytest.MonkeyPatch, **attributes: object) -> None:
    """Replace the connection to Ambee.

    :param monkeypatch: Fixture that puts the fake in place.
    :param attributes: Class attributes of ``FakeConnection`` to change.
    """
    connection = type("Connection", (FakeConnection,), attributes)
    monkeypatch.setattr(http.client, "HTTPSConnection", connection)


def test_weather(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pressure is the one at ground level, not the one at sea level."""
    fake_get(monkeypatch, WEATHER)
    assert etl.get_weather_info() == {
        "main": "ясно",
        "feels_like": 5,
        "pressure": 750.06,
        "wind": "Северный ветер, 3 м/с",
    }


def test_weather_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A refused request gives an error string."""
    fake_get(monkeypatch, {}, status=401)
    assert etl.get_weather_info() == "Ошибка: 401"


def test_pollen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Risks and counts are taken from the first record."""
    fake_connection(monkeypatch, body=json.dumps(POLLEN).encode())
    assert etl.get_pollen_info() == {
        "risk_grass": "Low",
        "risk_tree": "High",
        "risk_weed": "Low",
        "count_grass": 1,
        "count_tree": 2,
        "count_weed": 3,
        "birch_count": 4,
        "oak_count": 5,
    }


@pytest.mark.parametrize(
    "reply",
    [
        {"status": 403, "reason": "Forbidden"},
        {"error": OSError("no route to host")},
        {"body": b'{"data": []}'},
        {"body": b"<html>"},
    ],
    ids=["http-error", "network-error", "missing-field", "not-json"],
)
def test_pollen_failure(monkeypatch: pytest.MonkeyPatch, reply: dict) -> None:
    """Every failure of Ambee gives an error string."""
    fake_connection(monkeypatch, **reply)
    assert etl.get_pollen_info().startswith("Ошибка")


@pytest.mark.parametrize(
    "rows",
    [
        [{"flux": 100}, {"flux": 110}, {"flux": 160}],
        [{"flux_observed": 100}, {"flux_observed": 160}],
        [["time_tag", "flux"], ["2026-12-23", 110], ["2026-12-24", 160]],
    ],
    ids=["dict-rows", "dict-rows-old-key", "list-rows"],
)
def test_solar_flux(monkeypatch: pytest.MonkeyPatch, rows: list) -> None:
    """The last row counts, in each of the formats NOAA has used."""
    fake_get(monkeypatch, rows)
    assert etl.get_solar_flare_info() == {
        "value": 160,
        "interpretation": "Риск влияния на самочувствие очень мал",
    }


def test_solar_flux_without_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rows without a known key give an error string."""
    fake_get(monkeypatch, [{"other": 1}, {"other": 2}])
    assert etl.get_solar_flare_info() == "Ошибка: не удалось получить значение потока"


def test_geomagnetic(monkeypatch: pytest.MonkeyPatch) -> None:
    """The forecast is taken from the record "1"."""
    fake_get(monkeypatch, {"0": {"G": {"Scale": "4"}}, "1": {"G": {"Scale": "0"}}})
    assert etl.get_geomagnetic_info() == {"prediction": "Магнитных бурь нет"}


@pytest.mark.parametrize("source", [etl.get_solar_flare_info, etl.get_geomagnetic_info])
def test_noaa_failure(monkeypatch: pytest.MonkeyPatch, source: Callable[[], object]) -> None:
    """An HTTP error and a network error both give an error string."""
    fake_get(monkeypatch, {}, status=503)
    assert source().startswith("Ошибка запроса")
    break_get(monkeypatch)
    assert source().startswith("Ошибка запроса")


def test_weather_network_error_does_not_show_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """The error line goes to every subscriber, so it must not hold the address with the key."""
    break_get(monkeypatch)
    assert etl.get_weather_info() == "Ошибка запроса погоды: ConnectionError"


def test_weather_without_ground_pressure(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sea-level pressure must not silently take the place of the real one."""
    fake_get(monkeypatch, {**WEATHER, "main": {"feels_like": 5, "pressure": 1020}})
    assert etl.get_weather_info() == {
        "main": "ясно",
        "feels_like": 5,
        "pressure": None,
        "wind": "Северный ветер, 3 м/с",
    }


@pytest.mark.parametrize(
    ("source", "reply"),
    [
        (etl.get_weather_info, {}),
        (etl.get_weather_info, {**WEATHER, "weather": []}),
        (etl.get_solar_flare_info, []),
        (etl.get_solar_flare_info, [{"flux": 100}, {"flux": "unknown"}]),
        (etl.get_geomagnetic_info, {}),
        (etl.get_geomagnetic_info, {"1": {"G": None}}),
    ],
)
def test_unexpected_reply(monkeypatch: pytest.MonkeyPatch, source: Callable[[], object], reply: object) -> None:
    """A reply in another format gives an error string, not an exception."""
    fake_get(monkeypatch, reply)
    assert source().startswith("Ошибка в ответе")


def test_every_request_has_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a timeout a silent server would hold the morning message for ever."""
    timeouts = []

    class RecordingConnection(FakeConnection):
        """Connection to Ambee that notes its timeout and then fails."""

        error = OSError("no network")

        def __init__(self, host: str, **kwargs: object) -> None:
            """Note the timeout."""
            timeouts.append(kwargs.get("timeout"))

    def record(*args: object, **kwargs: object) -> None:
        """Note the timeout and fail."""
        timeouts.append(kwargs.get("timeout"))
        raise requests.ConnectionError("no network")

    monkeypatch.setattr(http.client, "HTTPSConnection", RecordingConnection)
    monkeypatch.setattr(requests, "get", record)
    etl.get_weather_info()
    etl.get_pollen_info()
    etl.get_solar_flare_info()
    etl.get_geomagnetic_info()
    assert timeouts == [REQUEST_TIMEOUT_SECONDS] * 4
