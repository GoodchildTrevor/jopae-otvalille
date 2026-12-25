"""Tests for the text of the morning message."""

import pytest
import requests

from python_scripts import message
from python_scripts.interpretations import interpret_geomagnetic_data

GOOD = {
    "get_weather_info": {
        "main": "ясно",
        "feels_like": 5,
        "pressure": 750.0,
        "wind": "Северный ветер, 3 м/с",
    },
    "get_pollen_info": {
        "risk_grass": "Low",
        "risk_tree": "Low",
        "risk_weed": "Moderate",
        "count_grass": 1,
        "count_tree": 2,
        "count_weed": 3,
        "birch_count": 4,
        "oak_count": 5,
    },
    "get_solar_flare_info": {"value": 120, "interpretation": "Влияние на здоровье нет"},
    "get_geomagnetic_info": {"prediction": "Магнитных бурь нет"},
}
BAD = {
    "get_weather_info": {**GOOD["get_weather_info"], "pressure": 739.99},
    "get_pollen_info": {**GOOD["get_pollen_info"], "risk_tree": "High"},
    "get_solar_flare_info": {"value": 210, "interpretation": "Риск плохого самочувствия"},
    "get_geomagnetic_info": {"prediction": "Ожидается слабая геомагнитная буря"},
}


def build_message(monkeypatch: pytest.MonkeyPatch, **changed: object) -> str:
    """Build the message from good data with some sources replaced.

    :param monkeypatch: Fixture that puts the fake sources in place.
    :param changed: Name of a source function and the data it returns instead.
    :return: Text of the morning message.
    """
    for name, data in {**GOOD, **changed}.items():
        monkeypatch.setattr(message, name, lambda data=data: data)
    return message.get_tg_jopae_message()


def test_nothing_is_bad(monkeypatch: pytest.MonkeyPatch) -> None:
    """Good data gives the calm first line and all details."""
    assert build_message(monkeypatch) == (
        "Сегодня жопа будет на месте\n\n"
        "За окном ясно\nПо ощущениям 5 градусов\nСеверный ветер, 3 м/с\nДавление 750.0 мм.рт.ст.\n"
        "Вспышки на Солнце: 120 SFU\nВлияние на здоровье нет \n"
        "Магнитных бурь нет\n"
    )


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("get_weather_info", "погоды"),
        ("get_pollen_info", "пыльцы"),
        ("get_solar_flare_info", "солнечных вспышек"),
        ("get_geomagnetic_info", "магнитных бурь"),
    ],
)
def test_one_bad_source(monkeypatch: pytest.MonkeyPatch, source: str, reason: str) -> None:
    """One bad source is the only reason in the first line."""
    text = build_message(monkeypatch, **{source: BAD[source]})
    assert text.startswith(f"Сегодня жопа отпадёт из-за {reason}\n\n")


def test_several_bad_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    """Several reasons are listed with commas."""
    changed = {name: BAD[name] for name in ("get_weather_info", "get_geomagnetic_info")}
    text = build_message(monkeypatch, **changed)
    assert text.startswith("Сегодня жопа отпадёт из-за погоды, магнитных бурь\n\n")


def test_everything_is_bad(monkeypatch: pytest.MonkeyPatch) -> None:
    """Four bad sources give the special first line."""
    text = build_message(monkeypatch, **BAD)
    assert text.startswith("Сегодня будет тотальный отвал жопы.")


@pytest.mark.parametrize("source", ["get_weather_info", "get_solar_flare_info", "get_geomagnetic_info"])
def test_failed_source_shows_its_error(monkeypatch: pytest.MonkeyPatch, source: str) -> None:
    """An error string goes into the message and is not a reason to worry."""
    text = build_message(monkeypatch, **{source: "Ошибка: 500"})
    assert text.startswith("Сегодня жопа будет на месте\n\n")
    assert "Ошибка: 500\n" in text


def test_unknown_pressure_is_not_a_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the pressure the rest of the weather is still shown."""
    weather = {**GOOD["get_weather_info"], "pressure": None}
    text = build_message(monkeypatch, get_weather_info=weather)
    assert text.startswith("Сегодня жопа будет на месте\n\nЗа окном ясно\n")
    assert "Давление: нет данных\n" in text


def test_message_goes_out_when_the_weather_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """A network error of one source must not stop the whole message."""

    def fail(*args: object, **kwargs: object) -> None:
        """Fail like a request without a network."""
        raise requests.ConnectionError("no network")

    # The real get_weather_info runs here, with a broken request inside it.
    weather = message.get_weather_info
    for name, data in GOOD.items():
        monkeypatch.setattr(message, name, lambda data=data: data)
    monkeypatch.setattr(message, "get_weather_info", weather)
    monkeypatch.setattr(requests, "get", fail)

    text = message.get_tg_jopae_message()
    assert "Ошибка запроса погоды" in text
    assert "Вспышки на Солнце: 120 SFU" in text
    assert "Магнитных бурь нет" in text


def test_unknown_storm_level_is_not_a_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """The text says that the level is unknown, the first line stays calm."""
    unknown = {"prediction": interpret_geomagnetic_data({"G": {"Scale": None}})}
    text = build_message(monkeypatch, get_geomagnetic_info=unknown)
    assert text.startswith("Сегодня жопа будет на месте\n\n")
    assert "Уровень геомагнитной активности неизвестен\n" in text
