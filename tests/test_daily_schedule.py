"""Calendar filtering, restart persistence, and failed-day retry coverage."""

import hashlib
import json
from datetime import date, datetime
from unittest.mock import MagicMock

import pytest

from agent.cloud_state import CloudState
from agent.models import EmailCategory
from agent.service import AgentService, IST
from agent.storage import StorageEngine
from tests.test_notifier import make_sample_data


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
    AgentService(gmail, state_factory(), notifier=MagicMock()).run_once(now=at(30))
    assert gmail.list_unprocessed_message_ids.call_count == 2
    assert state_factory().get_last_checked_date() == date(2026, 11, 30)


def test_dry_run_does_not_advance_date(state_factory):
    gmail = MagicMock()
    gmail.list_unprocessed_message_ids.return_value = []
    AgentService(gmail, state_factory(), notifier=MagicMock()).run_once(dry_run=True, now=at(29))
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


@pytest.mark.parametrize("has_unrelated_mail", [False, True])
def test_no_matches_confirmation_once_per_day(state_factory, has_unrelated_mail):
    gmail, notifier, classifier = MagicMock(), MagicMock(), MagicMock()
    email, classification = make_sample_data()
    classification.is_relevant = False
    classification.category = EmailCategory.NOT_RELEVANT
    gmail.list_unprocessed_message_ids.return_value = [email.message_id] if has_unrelated_mail else []
    gmail.get_email_message.return_value = email
    classifier.classify.return_value = classification
    service = AgentService(gmail, state_factory(), classifier, notifier)
    assert service.run_once(now=at(29))["no_matches_sent"] == 1
    notifier.send_no_matches.assert_called_once_with(date(2026, 11, 29), dry_run=False)
    notifier.send_notification.assert_not_called()
    AgentService(gmail, state_factory(), classifier, notifier).run_once(now=at(29))
    assert notifier.send_no_matches.call_count == 1
    service.run_once(now=at(30))
    assert notifier.send_no_matches.call_count == 2


def test_no_matches_delivery_failure_keeps_day_pending(state_factory):
    gmail, notifier = MagicMock(), MagicMock()
    gmail.list_unprocessed_message_ids.return_value = []
    notifier.send_no_matches.return_value = False
    service = AgentService(gmail, state_factory(), notifier=notifier)
    assert service.run_once(now=at(29))["notifications_failed"] == 1
    assert state_factory().get_last_checked_date() is None
    notifier.send_no_matches.return_value = True
    assert service.run_once(now=at(29))["no_matches_sent"] == 1
    assert state_factory().get_last_checked_date() == date(2026, 11, 29)


def test_partial_failure_does_not_report_no_matches_on_restart(state_factory):
    gmail, notifier, classifier = MagicMock(), MagicMock(), MagicMock()
    email, classification = make_sample_data()
    gmail.list_unprocessed_message_ids.return_value = [email.message_id, "unavailable"]
    gmail.get_email_message.side_effect = [email, None]
    classifier.classify.return_value = classification
    assert AgentService(gmail, state_factory(), classifier, notifier).run_once(now=at(29))["fetch_failed"] == 1
    assert state_factory().get_last_checked_date() is None
    # The relevant mail was read between attempts and no longer matches Gmail.
    gmail.list_unprocessed_message_ids.return_value = []
    AgentService(gmail, state_factory(), classifier, notifier).run_once(now=at(29))
    notifier.send_no_matches.assert_not_called()
    assert state_factory().get_last_checked_date() == date(2026, 11, 29)
