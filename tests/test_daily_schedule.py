"""Calendar filtering, restart persistence, and failed-day retry coverage."""

import hashlib
import json
from datetime import date, datetime
from unittest.mock import MagicMock

import pytest

from agent.cloud_state import CloudState
from agent.service import AgentService, IST
from agent.storage import StorageEngine


@pytest.fixture(params=["sqlite", "cloud"])
def state_factory(request, tmp_path):
    path = tmp_path / ("state.db" if request.param == "sqlite" else "state.json")
    return lambda: StorageEngine(path) if request.param == "sqlite" else CloudState(path)


def at(day, hour=20):
    return datetime(2026, 11, day, hour, tzinfo=IST)


def test_daily_window_and_restart(state_factory):
    gmail = MagicMock()
    gmail.list_unprocessed_message_ids.return_value = []
    state = state_factory()
    service = AgentService(gmail, state, MagicMock(), MagicMock())
    service.run_once(now=at(29, 19))
    gmail.list_unprocessed_message_ids.assert_not_called()
    service.run_once(now=at(29))
    query = gmail.list_unprocessed_message_ids.call_args.kwargs["query"]
    lower = int(at(29, 0).timestamp())
    upper = int(at(30, 0).timestamp())
    assert query == f"is:unread after:{lower - 1} before:{upper}"
    assert state_factory().get_last_checked_date() == date(2026, 11, 29)
    gmail.reset_mock()
    restored = AgentService(gmail, state_factory(), MagicMock(), MagicMock())
    restored.run_once(now=at(30, 19))
    gmail.list_unprocessed_message_ids.assert_not_called()
    restored.run_once(now=at(30))
    assert f"after:{upper - 1}" in gmail.list_unprocessed_message_ids.call_args.kwargs["query"]
    assert state_factory().get_last_checked_date() == date(2026, 11, 30)


def test_missed_days_catch_up_without_pre_start_mail(state_factory):
    gmail = MagicMock()
    gmail.list_unprocessed_message_ids.return_value = []
    AgentService(gmail, state_factory()).run_once(now=at(30))
    assert gmail.list_unprocessed_message_ids.call_count == 2
    assert state_factory().get_last_checked_date() == date(2026, 11, 30)


def test_dry_run_does_not_advance_date(state_factory):
    gmail = MagicMock()
    gmail.list_unprocessed_message_ids.return_value = []
    AgentService(gmail, state_factory()).run_once(dry_run=True, now=at(29))
    assert state_factory().get_last_checked_date() is None


def test_failed_fetch_does_not_advance_date(state_factory):
    gmail = MagicMock()
    gmail.list_unprocessed_message_ids.return_value = ["unavailable"]
    gmail.get_email_message.return_value = None
    stats = AgentService(gmail, state_factory()).run_once(now=at(30))
    assert stats["fetch_failed"] == 1
    assert gmail.list_unprocessed_message_ids.call_count == 1
    assert state_factory().get_last_checked_date() is None


def test_failed_listing_does_not_advance_date(state_factory):
    gmail = MagicMock()
    gmail.list_unprocessed_message_ids.side_effect = RuntimeError("offline")
    with pytest.raises(RuntimeError):
        AgentService(gmail, state_factory()).run_once(now=at(29))
    assert state_factory().get_last_checked_date() is None


def test_legacy_cloud_state_keeps_duplicate_tracking(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps([hashlib.sha256(b"old-message").hexdigest()]))
    state = CloudState(path)
    assert state.is_processed("old-message")
    assert state.get_last_checked_date() is None
    state.set_last_checked_date(date(2026, 11, 29))
    assert CloudState(path).is_processed("old-message")
