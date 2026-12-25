# Порог низкого давления
PRESSURE_THRESHOLD = 740

# Константы для перевода давления
HPA_TO_MMHG_COEFF = 0.75006
PRESSURE_ROUND_PRECISION = 2

# Константы для направления ветра
WIND_SECTOR_COUNT = 8
WIND_SECTOR_DEG = 360 // WIND_SECTOR_COUNT

# Константы для интерпретации солнечных вспышек
SOLAR_FLARE_NO_EFFECT = 150
SOLAR_FLARE_LOW_RISK = 200

# Константы для интерпретации геомагнитной активности
G_SCALE_NONE = "0"
G_SCALE_WEAK = "1"
G_SCALE_MODERATE = "2"
G_SCALE_STRONG = "3"
G_SCALE_POWERFUL = {"4", "5"}

# Forecast texts that are not a reason to worry; message.py compares the forecast with them.
G_TEXT_NO_STORM = "Магнитных бурь нет"
G_TEXT_UNKNOWN = "Уровень геомагнитной активности неизвестен"

# Сообщения
GREETINGS = "Привет! Подписка на утренние сообщения об отвале жопы оформлена ☀️"

DB_PATH = "subscriptions.db"

# Seconds a scheduled job may start late and still run. The APScheduler default
# is 1 second: with several subscribers at the same minute, every job that waited
# longer than that for the event loop was skipped without a retry.
MISFIRE_GRACE_TIME_SECONDS = 3600

# Longest wait of one request to a data source, in seconds: for the connection and for each
# part of the reply. The four sources are asked one after another, so a dead network can
# delay the morning message by about four times this value or a little more.
REQUEST_TIMEOUT_SECONDS = 10

HELP_MESSAGE = (
    "🤖 Бот присылает ежедневное утреннее сообщение в 7:00\n\n"
    "Команды:\n"
    "/start — подписаться на рассылку\n"
    "/stop  — отписаться\n"
    "/help  — показать это сообщение"
)
