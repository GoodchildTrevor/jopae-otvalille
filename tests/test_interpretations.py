"""Tests for the functions that turn numbers into words."""

from typing import Union

import pytest

from python_scripts.interpretations import (
    hpa_to_mmhg,
    interpret_geomagnetic_data,
    interpret_solar_flare_data,
    wind_direction,
)


@pytest.mark.parametrize(
    ("degrees", "expected"),
    [
        (0, "Северный"),
        (22, "Северный"),
        (23, "Северо-восточный"),
        (90, "Восточный"),
        (180, "Южный"),
        (270, "Западный"),
        (337, "Северо-западный"),
        (350, "Северный"),
        (360, "Северный"),
    ],
)
def test_wind_direction(degrees: float, expected: str) -> None:
    """The circle is cut into eight sectors, and north covers both ends of it."""
    assert wind_direction(degrees) == expected


@pytest.mark.parametrize(
    ("flux", "expected"),
    [
        (149, "Влияние на здоровье нет"),
        (150, "Риск влияния на самочувствие очень мал"),
        (199, "Риск влияния на самочувствие очень мал"),
        (200, "Риск плохого самочувствия"),
        ("200", "Риск плохого самочувствия"),
    ],
)
def test_solar_flux_limits(flux: Union[int, str], expected: str) -> None:
    """The limits are 150 and 200; NOAA has sent both numbers and strings."""
    assert interpret_solar_flare_data(flux) == expected


@pytest.mark.parametrize(
    ("scale", "expected"),
    [
        ("0", "Магнитных бурь нет"),
        ("1", "Ожидается слабая геомагнитная буря"),
        ("2", "Ожидается умеренная геомагнитная буря"),
        ("3", "Ожидается сильная геомагнитная буря"),
        ("4", "Ожидается мощная геомагнитная буря"),
        ("5", "Ожидается мощная геомагнитная буря"),
        (None, "Уровень геомагнитной активности неизвестен"),
    ],
)
def test_storm_scale(scale: object, expected: str) -> None:
    """Every level of the G scale has its own text."""
    assert interpret_geomagnetic_data({"G": {"Scale": scale}}) == expected


def test_pressure_conversion() -> None:
    """Pressure goes from hPa to mmHg with two decimals."""
    assert hpa_to_mmhg(1000) == 750.06
    assert hpa_to_mmhg(986.6) == 740.01
