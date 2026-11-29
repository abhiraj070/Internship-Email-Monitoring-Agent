"""Minimal persistent deduplication state for public GitHub repositories."""

import hashlib
import json
from datetime import date
from pathlib import Path

from agent.models import ProcessedRecord


class CloudState:
    """Store only SHA-256 message IDs, without subjects, senders, or email text."""

    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text()) if path.exists() else []
        self.last_checked_date = None
        self.relevant_date = None
        if isinstance(data, dict):
            if data.get("relevant_date") is not None:
                self.relevant_date = date.fromisoformat(data["relevant_date"])
            checkpoint = data.get("last_checked_date")
            if checkpoint is not None:
                self.last_checked_date = date.fromisoformat(checkpoint)
            data = data.get("processed_ids")
        if not isinstance(data, list) or any(
            not isinstance(item, str) or len(item) != 64
            or any(c not in "0123456789abcdef" for c in item)
            for item in data
        ):
            raise ValueError("Invalid cloud state; refusing to reset duplicate tracking")
        self.processed = set(data)

    def is_processed(self, message_id: str) -> bool:
        return self._key(message_id) in self.processed

    def get_last_checked_date(self):
        return self.last_checked_date

    def has_relevant_for_date(self, day: date) -> bool:
        return self.relevant_date == day

    def mark_date_relevant(self, day: date) -> None:
        self.relevant_date = day
        self._save()

    def set_last_checked_date(self, day: date) -> None:
        self.last_checked_date = day
        self._save()

    @staticmethod
    def _key(message_id: str) -> str:
        return hashlib.sha256(message_id.encode()).hexdigest()

    def mark_processed(self, record: ProcessedRecord) -> None:
        if not record.notification_sent and record.category != "NOT_RELEVANT":
            return
        self.processed.add(self._key(record.message_id))
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({
            "processed_ids": sorted(self.processed),
            "last_checked_date": self.last_checked_date.isoformat() if self.last_checked_date else None,
            "relevant_date": self.relevant_date.isoformat() if self.relevant_date else None,
        }) + "\n")
        temporary.replace(self.path)
