import os
from dotenv import load_dotenv

import json
import http.client
import requests

from python_scripts.config.consts import REQUEST_TIMEOUT_SECONDS
from python_scripts.config.endpoints import (
    AMBEE_URL,
    OPEN_WEATHER_URL,
    GEOMAGNETIC_URL,
    X_RAY_URL
)
from python_scripts.interpretations import (
    hpa_to_mmhg,
    wind_direction,
    interpret_solar_flare_data,
    interpret_geomagnetic_data
)

load_dotenv()

OPEN_WEATHER_API = os.getenv("OPEN_WEATHER")
AMBEE_API = os.getenv("AMBEE")
LAT = os.getenv("LAT")
LON = os.getenv("LON")

# Параметры запроса для OpenWeatherMap
params = {
    "lat": LAT,
    "lon": LON,
    "appid": OPEN_WEATHER_API,
    "exclude": "minutely,hourly,alerts",  # Исключаем ненужные секции
    "units": "metric",  # Градусы Цельсия
    "lang": "ru"        # Русский язык
}

# Заголовки для API Ambee
headers = {
    'x-api-key': AMBEE_API,
    'Content-type': "application/json"
}


def get_weather_info():
    """
    Get the current weather from OpenWeatherMap.

    :return: Weather fields for the message, or a string with the error. ``pressure`` is
        ``None`` when the service does not know the pressure at ground level.
    """
    data = dict()
    try:
        response = requests.get(OPEN_WEATHER_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
        if response.status_code != 200:
            return f"Ошибка: {response.status_code}"

        weather = response.json()
        # Распаковка нужных данных
        main = weather['weather'][0]['description']
        direction = wind_direction(weather['wind']['deg'])  # Направление ветра
        speed = weather['wind']['speed']
        feels_like = weather['main']['feels_like']
        # The field "pressure" is reduced to sea level. The threshold is meant for the real
        # pressure at ground level, so the other field cannot replace a missing one.
        ground_level = weather['main'].get('grnd_level')
        pressure = None if ground_level is None else hpa_to_mmhg(ground_level)
        # Сохраняем информацию
        data['main'] = main
        data['feels_like'] = feels_like
        data['pressure'] = pressure
        data['wind'] = f"{direction} ветер, {speed} м/с"

        return data
    except requests.RequestException as e:
        # The text of the exception holds the full address with the API key, and the
        # subscribers see this line.
        return f"Ошибка запроса погоды: {type(e).__name__}"
    except (LookupError, TypeError, AttributeError, ValueError) as e:
        return f"Ошибка в ответе сервиса погоды: {e!r}"


def get_pollen_info():
    """Получение данных о пыльце от Ambee."""
    conn = http.client.HTTPSConnection("api.ambeedata.com", timeout=REQUEST_TIMEOUT_SECONDS)
    url = AMBEE_URL.format(lat=LAT, lon=LON)
    data = dict()

    try:
        conn.request("GET", url, headers=headers)
        res = conn.getresponse()

        if res.status != 200:
            return f"Ошибка: сервер вернул код {res.status} - {res.reason}"

        response = res.read().decode("utf-8")
        pollen_data = json.loads(response)['data'][0]

        # Сохраняем уровни риска и концентрации по типам пыльцы
        data["risk_grass"] = pollen_data["Risk"]["grass_pollen"]
        data["risk_tree"] = pollen_data["Risk"]["tree_pollen"]
        data["risk_weed"] = pollen_data["Risk"]["weed_pollen"]

        data["count_grass"] = pollen_data["Count"]["grass_pollen"]
        data["count_tree"] = pollen_data["Count"]["tree_pollen"]
        data["count_weed"] = pollen_data["Count"]["weed_pollen"]

        data["birch_count"] = pollen_data["Species"]["Tree"]["Birch"]
        data["oak_count"] = pollen_data["Species"]["Tree"]["Oak"]

        return data

    except Exception as e:
        return f"Ошибка при запросе данных: {e}"

    finally:
        conn.close()


def get_solar_flare_info():
    """
    Get the latest solar radio flux from NOAA.

    :return: The flux and its meaning, or a string with the error.
    """
    try:
        response = requests.get(X_RAY_URL, timeout=REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.RequestException as e:
        return f"Ошибка запроса: {e}"

    try:
        x_ray = response.json()
        rows = x_ray[1:]
        latest_record = rows[-1]

        if isinstance(latest_record, dict):
            # Dict format — use the correct key name from the API
            flux_value = latest_record.get("flux") or latest_record.get("flux_observed")
        else:
            # List format — original assumption
            flux_value = latest_record[1]

        if flux_value is None:
            return "Ошибка: не удалось получить значение потока"

        interpretation = interpret_solar_flare_data(flux_value)
    except (LookupError, TypeError, ValueError) as e:
        return f"Ошибка в ответе NOAA: {e!r}"

    return {
        'value': flux_value,
        'interpretation': interpretation
    }


def get_geomagnetic_info():
    """
    Get the forecast of geomagnetic activity from NOAA.

    :return: The forecast as text, or a string with the error.
    """
    try:
        response = requests.get(GEOMAGNETIC_URL, timeout=REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.RequestException as e:
        return f"Ошибка запроса: {e}"

    try:
        prediction = interpret_geomagnetic_data(response.json()["1"])
    except (LookupError, TypeError, ValueError) as e:
        return f"Ошибка в ответе NOAA: {e!r}"

    return {
        'prediction': prediction
    }
