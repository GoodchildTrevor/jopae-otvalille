FROM python:3.12-slim

# Рабочая директория - корень проекта
WORKDIR /app

# Exact versions only: --no-deps installs nothing that is not listed, and "pip check" stops
# the build when a package is missing or two versions do not fit.
COPY requirements.lock .
RUN pip install --no-cache-dir --no-deps -r requirements.lock && pip check

COPY python_scripts ./python_scripts

# Добавляем путь к Python чтобы видел python_scripts
ENV PYTHONPATH=/app

# Запускаем
CMD ["python", "python_scripts/jopae_tg_bot.py"]
