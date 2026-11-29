# Internship Email Monitoring Agent

An intelligent, non-destructive email-monitoring agent designed to scan your Gmail inbox and detect emails related to internships, job applications, assessments, interviews, and recruiter communications. It sends structured, prioritized alerts directly to your Discord channel via webhook so you never miss a deadline or opportunity.

---

## 🎯 Features

- **Non-Destructive Gmail Monitoring**: Uses the strict `gmail.readonly` OAuth2 scope. Never archives, deletes, or marks emails as read.
- **Intelligent Classification**: Analyzes sender, subject, full body, deadlines, and expected actions into 8 discrete categories:
  - `INTERNSHIP_OPPORTUNITY`
  - `APPLICATION_UPDATE`
  - `INTERVIEW`
  - `ASSESSMENT`
  - `RECRUITER_COMMUNICATION`
  - `OTHER_INTERNSHIP_RELATED`
  - `NOT_RELEVANT`
  - `REVIEW_REQUIRED` (Uncertain/suspicious emails flagged for manual check)
- **Priority Determination**:
  - 🔴 **HIGH**: Interview invitations, assessment invitations, urgent deadlines, offer letters.
  - 🟡 **MEDIUM**: Application status changes, recruiter inquiries, new openings.
  - 🟢 **LOW**: Curated newsletters, general announcements.
- **Duplicate Prevention Engine**: SQLite-backed deduplication tracks unique message IDs and thread histories so you never receive duplicate notifications.
- **Gmail Links**: Alerts select the monitored Gmail account and link to the email's conversation in All Mail. A **Find exact email** fallback searches by the unique RFC Message-ID when available; Gmail may show a matching result to click. Links continue to locate archived messages.
- **Security Guardrails**:
  - Treats email text as untrusted.
  - Strips HTML scripts/styles safely.
  - Detects phishing/fraud markers (e.g. wire transfer, telegram requests).
  - Never auto-replies or executes embedded commands.

---

## 🔔 Discord Alert Format

```text
🔔 NEW INTERNSHIP EMAIL

Company: [Company Name]
Category: [Classification]
Sender: [Sender]
Subject: [Email Subject]

Summary:
[Concise summary of the email]

Action Required:
[What the user needs to do, if anything]

Deadline:
[Deadline, if mentioned]

Priority:
[HIGH / MEDIUM / LOW]

Email Link:
[Direct Gmail link]
```

---

## 🛠️ Setup & Installation

### 1. Prerequisites
- Python 3.10+
- Google Cloud Console project with the **Gmail API** enabled and `credentials.json` (OAuth Desktop app) downloaded.
- A Discord server with a Webhook URL created (Server Settings > Integrations > Webhooks).

### 2. Installation
```bash
git clone https://github.com/abhiraj070/Internship-Email-Monitoring-Agent.git
cd Internship-Email-Monitoring-Agent

# Set up virtual environment
python -m venv .venv
# Windows:
.\.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Environment Configuration
Copy the template and configure your parameters:
```bash
copy .env.example .env
```
Edit `.env`:
```env
DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/YOUR_ID/YOUR_TOKEN"
GMAIL_CREDENTIALS_PATH="credentials.json"
MONITOR_START_DATE="2026-11-29"
CHECK_INTERVAL_SECONDS=300
```

Place your Google Cloud `credentials.json` in the root folder.

### Dedicated Discord channel

Use the dedicated email-alerts webhook for this agent. The internship listings bot uses a separate webhook in `#internship-updates`. In Discord, open **Server Settings > Integrations > Webhooks** to inspect each webhook's destination. A webhook token alone cannot change its channel.

Set `DISCORD_WEBHOOK_URL` in your local `.env` to that webhook URL. Keep it out of Git. If you create a replacement webhook instead, update every running sender and its deployment secrets as well.

Verify delivery with `python main.py --test-discord` and check that the test appears in the email-alerts channel. This command exits with an error when delivery fails. Gmail authentication is separate and is required for email monitoring.

Historical posts stay in their original channel when a webhook is moved; copy or forward the earlier updates into the new channel if needed.

### 4. Authenticate Gmail
Run the one-time authentication flow to generate `token.json`:
```bash
python main.py --auth
```

### 5. Verify Discord Webhook
Send a test alert to your Discord channel:
```bash
python main.py --test-discord
```

---

## 🚀 Running the Agent

### GitHub Actions (cloud hosting)

Follow [the Gmail authorization and GitHub Actions setup guide](docs/GITHUB_ACTIONS_SETUP.md). The included workflow runs once daily at approximately 8 PM IST after you configure its two repository secrets and set `EMAIL_MONITOR_ENABLED=true`. It keeps hashed duplicate-tracking state and the last successfully checked date on a separate branch, preserves completed deliveries after partial failures, and does not commit email content or credentials.

### Start Continuous Monitoring
Wakes every 300 seconds (or configured interval); processes pending calendar dates when due at 8 PM IST:
```bash
python main.py
```

### Run a Single Cycle (Cron or Scheduled Task)
```bash
python main.py --once
```

### Dry Run (Simulate without sending notifications)
```bash
python main.py --dry-run
```

### Check Agent & Database Status
```bash
python main.py --status
```

---

## 🧪 Testing

Run the full pytest suite:
```bash
pytest -v
```
The tests cover classification, parsing, HTML sanitization, persistent deduplication, priority rules, pagination, and notification delivery failures.

Failed alerts remain eligible on the next cycle, including unsuccessful records created by older versions. Dry runs leave processed state unchanged and count previews separately from delivered alerts. Missing webhook configuration fails explicitly. Discord requests disable mentions, bound long email text to message/embed limits, request delivery confirmation, and retry rate limits and temporary server/network failures. A timeout after Discord accepts a message can still cause a duplicate on retry.

`MAX_EMAILS_PER_POLL` controls Gmail's page size (1–500). All matching pages are scanned so processed unread messages cannot block other eligible emails. Daily monitoring starts on **29 November 2026** (`MONITOR_START_DATE`). At approximately **8 PM IST**, it queries only unread emails received on that IST calendar date, including archived unread emails. It saves the completed date and checks the following date on the next evening. Emails before the start date are excluded. Gmail searches use epoch timestamps to avoid timezone ambiguity; the daily service builds its own query and does not use `GMAIL_SEARCH_QUERY` or its old rolling filter. The agent leaves emails unread; persistent tracking prevents duplicate alerts.

Missed dates from the start date onward are checked oldest first. A failed Gmail listing, message fetch, or alert delivery leaves that date pending; completed alerts retain their duplicate tracking. A successful day with no relevant unread emails sends a dated Discord confirmation, such as "No internship emails found for 29/11/2026 (IST)." The date is checkpointed only after delivery succeeds, so failed confirmations are retried. Relevance is remembered across partial failures and restarts to avoid sending a false no-matches message. Dry runs do not save dates or processed messages. **Emails arriving after a date has been completed (normally after 8 PM) are excluded from future daily checks**, as the next evening checks only the next calendar date. GitHub may delay the scheduled run. Local and cloud state are independent.
