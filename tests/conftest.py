"""Keep daily monitoring tests independent of the machine's clock."""

from datetime import datetime

import pytest

from agent.service import IST


@pytest.fixture(autouse=True)
def monitoring_clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 29, 20, 0, tzinfo=IST).astimezone(tz)

    monkeypatch.setattr("agent.service.datetime", Clock)

