import logging
import os
import random
import time
from datetime import date

import yaml
from dotenv import load_dotenv

from lib.db import get_approved_emails, get_connection, init_db, mark_sent
from lib.gmail_client import send_email

load_dotenv()

PROJECT_ROOT = os.path.dirname(__file__)

logging.basicConfig(
    filename=os.path.join(PROJECT_ROOT, "send_errors.log"),
    format="%(asctime)s %(levelname)s: %(message)s",
    level=logging.ERROR,
)


def _default_progress(text, level="info", data=None):
    print(text)


def load_config():
    with open(os.path.join(PROJECT_ROOT, "config.yaml")) as f:
        return yaml.safe_load(f)


def count_sent_today():
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM emails WHERE status = 'sent' AND DATE(sent_at) = ?",
            (date.today().isoformat(),),
        ).fetchone()
        return row["cnt"]
    finally:
        conn.close()


def sent_today() -> int:
    return count_sent_today()


def pending_count() -> int:
    return len(get_approved_emails())


def run(progress=None, stop_check=None) -> dict:
    progress = progress or _default_progress
    init_db()
    config = load_config()

    send_limits = config.get("send_limits", {})
    max_per_day = send_limits.get("max_per_day", 15)
    min_delay = send_limits.get("min_delay_seconds", 300)
    max_delay = send_limits.get("max_delay_seconds", 900)
    sender_email = config.get("sender_email", "")
    resume_path = os.path.join(PROJECT_ROOT, config.get("resume_path", "resume.pdf"))

    approved = get_approved_emails()
    stats = {"sent": 0, "errors": 0, "remaining": len(approved), "delay_total_seconds": 0}

    if not approved:
        progress("No approved emails to send.", "info")
        return stats

    today_sent = count_sent_today()
    remaining_quota = max(0, max_per_day - today_sent)

    if remaining_quota == 0:
        progress(f"Daily limit reached ({max_per_day}). Try again tomorrow.", "warn")
        return stats

    smtp_username = os.getenv("GMAIL_ADDRESS", "").strip()
    smtp_password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not smtp_username or not smtp_password:
        progress(
            "Missing GMAIL_ADDRESS or GMAIL_APP_PASSWORD in .env. Set them in Settings.",
            "error",
        )
        return stats

    to_send = approved[:remaining_quota]
    to_send_count = len(to_send)
    sent_count = 0
    error_count = 0
    delay_total = 0

    for i, email in enumerate(to_send, 1):
        if stop_check and stop_check():
            break

        progress(
            f"Sending to {email['name']} at {email['university']}",
            "info",
            {"current": i, "total": to_send_count},
        )

        thread_id = send_email(
            email["prof_email"], email["subject"], email["body"],
            sender_email, resume_path,
            smtp_username=smtp_username, smtp_password=smtp_password,
        )

        if thread_id:
            mark_sent(email["id"], thread_id)
            sent_count += 1
            progress(f"  Sent (thread: {thread_id})", "success")
        else:
            error_count += 1
            logging.error(f"Failed to send to {email['name']} ({email['prof_email']})")
            progress(f"  Send failed - logged", "error")

        if i < to_send_count:
            delay = random.randint(min_delay, max_delay)
            delay_total += delay
            remaining = delay
            while remaining > 0:
                if stop_check and stop_check():
                    break
                # Re-emit status periodically (every ~10s) so the UI sees progress.
                if remaining == delay or remaining % 10 == 0:
                    progress(f"  Waiting {remaining}s before next send...", "info")
                chunk = 1
                time.sleep(chunk)
                remaining -= chunk
            if stop_check and stop_check():
                break

    remaining_in_queue = len(approved) - sent_count
    progress(
        f"Sent {sent_count} emails, {remaining_in_queue} remaining in queue",
        "success",
    )

    return {
        "sent": sent_count,
        "errors": error_count,
        "remaining": remaining_in_queue,
        "delay_total_seconds": delay_total,
    }


def main():
    run()


if __name__ == "__main__":
    main()
