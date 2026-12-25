"""Tests for the Telegram bot module."""

import asyncio
import os
from datetime import datetime, timezone

import pytest

# A PC may lack these two packages. In CI a missing package must be an error, not a skip.
if "CI" not in os.environ:
    pytest.importorskip("aiogram", reason="aiogram is not installed")
    pytest.importorskip("apscheduler", reason="APScheduler is not installed")

from python_scripts import jopae_tg_bot  # noqa: E402


def test_restore_makes_one_job_per_subscriber(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every subscriber gets one job at 07:00 in the timezone from the settings."""
    monkeypatch.setattr(jopae_tg_bot, "get_all_subscribers", lambda: [1, -100])
    try:
        asyncio.run(jopae_tg_bot.restore_scheduled_jobs())
        asyncio.run(jopae_tg_bot.restore_scheduled_jobs())
        jobs = {job.id: job for job in jopae_tg_bot.scheduler.get_jobs()}
    finally:
        jopae_tg_bot.scheduler.remove_all_jobs()

    assert sorted(jobs) == ["job_-100", "job_1"]
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    for chat_id in (1, -100):
        job = jobs[f"job_{chat_id}"]
        assert job.args == (chat_id,)
        # Yekaterinburg is five hours ahead of UTC, so 07:00 there is 02:00 UTC.
        next_run = job.trigger.get_next_fire_time(None, now)
        assert next_run == datetime(2026, 1, 2, 2, 0, tzinfo=timezone.utc)
