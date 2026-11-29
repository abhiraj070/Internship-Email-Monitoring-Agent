"""
Core agent service orchestrating email monitoring, classification,
persistent deduplication, and Discord notifications.
"""

import logging
import signal
import sys
import time
from datetime import date, datetime, time as day_time, timedelta, timezone
from typing import Dict, Any, Optional

from agent.config import settings
from agent.gmail_client import GmailClient
from agent.storage import StorageEngine
from agent.classifier import EmailClassifier
from agent.notifier import DiscordNotifier
from agent.models import ProcessedRecord

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


class AgentService:
    """Orchestrates the lifecycle and polling cycles of the monitoring agent."""

    def __init__(
        self,
        gmail_client: Optional[GmailClient] = None,
        storage: Optional[StorageEngine] = None,
        classifier: Optional[EmailClassifier] = None,
        notifier: Optional[DiscordNotifier] = None,
    ):
        self.gmail = gmail_client or GmailClient()
        self.storage = storage or StorageEngine()
        self.classifier = classifier or EmailClassifier()
        self.notifier = notifier or DiscordNotifier()
        self._running = False

    def run_once(self, dry_run: bool = False, now: Optional[datetime] = None) -> Dict[str, Any]:
        """Check each pending calendar date after 8 PM IST, oldest first."""
        current = now.astimezone(IST) if now else datetime.now(IST)
        start = date.fromisoformat(settings.MONITOR_START_DATE)
        last = self.storage.get_last_checked_date()
        day = max(start, last + timedelta(days=1)) if last else start
        latest = current.date()
        if current.hour < settings.DAILY_CHECK_HOUR:
            latest -= timedelta(days=1)
        totals = self._empty_stats()
        while day <= latest:
            stats = self._process_day(day, dry_run)
            if (not stats["relevant"] and not stats["fetch_failed"]
                    and not stats["notifications_failed"]
                    and not self.storage.has_relevant_for_date(day)):
                success = self.notifier.send_no_matches(day, dry_run=dry_run)
                if dry_run:
                    stats["notifications_previewed"] += 1
                elif success:
                    stats["no_matches_sent"] += 1
                else:
                    stats["notifications_failed"] += 1
            for key in totals:
                totals[key] += stats[key]
            if stats["notifications_failed"] or stats["fetch_failed"]:
                break
            if not dry_run:
                self.storage.set_last_checked_date(day)
            day += timedelta(days=1)
        return totals

    @staticmethod
    def _empty_stats():
        return dict.fromkeys((
            "retrieved", "unprocessed", "relevant", "notifications_sent",
            "notifications_failed", "notifications_previewed", "skipped_already_processed",
            "fetch_failed",
            "no_matches_sent",
        ), 0)

    def _process_day(self, day: date, dry_run: bool) -> Dict[str, Any]:
        """
        Executes a single monitoring cycle:
        1. Retrieve newly received emails.
        2. Identify unprocessed messages.
        3. Extract relevant information.
        4. Classify each email.
        5. Evaluate its importance.
        6. Generate a concise summary.
        7. Send a Discord notification for relevant emails.
        8. Record processed email IDs.
        9. The caller confirms a successful day with no relevant emails.
        """
        stats = self._empty_stats()

        logger.info("Starting email monitoring cycle...")

        # 1. Retrieve newly received emails
        midnight = datetime.combine(day, day_time.min, tzinfo=IST)
        # Epoch boundaries avoid Gmail's default Pacific-time date interpretation.
        # after is exclusive, so include the midnight second explicitly.
        query = (f"is:unread after:{int(midnight.timestamp()) - 1} "
                 f"before:{int((midnight + timedelta(days=1)).timestamp())}")
        message_ids = self.gmail.list_unprocessed_message_ids(query=query)
        stats["retrieved"] = len(message_ids)

        if not message_ids:
            logger.info("No unread emails found for %s (IST)", day)
            return stats

        for msg_id in message_ids:
            # 2. Identify unprocessed messages
            if self.storage.is_processed(msg_id):
                stats["skipped_already_processed"] += 1
                logger.debug("Message %s already processed. Skipping.", msg_id)
                continue

            stats["unprocessed"] += 1

            # 3. Extract relevant information
            email_msg = self.gmail.get_email_message(msg_id)
            if not email_msg:
                stats["fetch_failed"] += 1
                logger.warning("Could not retrieve email message for id %s", msg_id)
                continue

            # 4, 5, 6. Classify each email, evaluate importance, generate summary
            classification = self.classifier.classify(email_msg)
            logger.info(
                "Processed email '%s' | Category: %s | Priority: %s | Company: %s",
                email_msg.subject,
                classification.category.value,
                classification.priority.value,
                classification.company_name,
            )

            notification_sent = False
            # 7. Send Discord notification for relevant emails
            if classification.is_relevant:
                stats["relevant"] += 1
                if not dry_run:
                    # Remember relevance across partial failures and restarts,
                    # even if the user reads the message before the next retry.
                    self.storage.mark_date_relevant(day)
                success = self.notifier.send_notification(
                    email=email_msg,
                    classification=classification,
                    dry_run=dry_run,
                )
                if dry_run:
                    stats["notifications_previewed"] += 1
                elif success:
                    stats["notifications_sent"] += 1
                    notification_sent = True
                else:
                    stats["notifications_failed"] += 1
                    # Leave failures eligible for delivery on the next cycle.
                    continue

            if dry_run:
                continue

            # 8. Record processed email ID in persistent storage
            record = ProcessedRecord(
                message_id=email_msg.message_id,
                thread_id=email_msg.thread_id,
                subject=email_msg.subject,
                sender=email_msg.display_sender,
                category=classification.category.value,
                priority=classification.priority.value,
                processed_at=datetime.now(timezone.utc),
                notification_sent=notification_sent,
            )
            self.storage.mark_processed(record)

        logger.info(
            "Cycle finished. Retrieved: %d, Unprocessed: %d, Relevant: %d, Alerts sent: %d",
            stats["retrieved"],
            stats["unprocessed"],
            stats["relevant"],
            stats["notifications_sent"],
        )
        return stats

    def start_loop(self, interval_seconds: Optional[int] = None, dry_run: bool = False):
        """Run continuous monitoring cycles at the configured interval."""
        interval = interval_seconds or settings.CHECK_INTERVAL_SECONDS
        self._running = True

        def handle_shutdown(signum, frame):
            logger.info("Shutdown signal received. Stopping monitoring agent...")
            self._running = False
            sys.exit(0)

        signal.signal(signal.SIGINT, handle_shutdown)
        signal.signal(signal.SIGTERM, handle_shutdown)

        logger.info("Internship Email Monitoring Agent started.")
        logger.info("Polling every %d seconds. Press Ctrl+C to stop.", interval)

        while self._running:
            try:
                self.run_once(dry_run=dry_run)
            except Exception as e:
                logger.error("Error during monitoring cycle: %s", e, exc_info=True)

            logger.info("Sleeping for %d seconds...", interval)
            time.sleep(interval)
