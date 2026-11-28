import os
import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
PROJECT_ROOT = os.path.dirname(os.path.dirname(__file__))


def send_email(to_email, subject, body, sender_email, resume_path,
               smtp_username=None, smtp_password=None):
    """Send a plain-text email with a PDF attachment via Gmail SMTP.

    Authenticates as `smtp_username` (your Gmail address) using `smtp_password`
    (a Gmail App Password — NOT your regular password). Reads from env vars
    GMAIL_ADDRESS / GMAIL_APP_PASSWORD if those args aren't passed.

    The `From:` header is set to `sender_email`. To use a non-Gmail address as
    sender (e.g., a school address), it must be configured as a verified
    "Send mail as" alias in your Gmail account.

    Returns a fake "thread id" string on success (Gmail SMTP doesn't expose
    thread IDs, so we return a timestamp-based one for DB tracking), or None
    on failure.
    """
    smtp_username = smtp_username or os.getenv("GMAIL_ADDRESS", "").strip()
    smtp_password = smtp_password or os.getenv("GMAIL_APP_PASSWORD", "").strip()

    if not smtp_username or not smtp_password:
        return None

    try:
        message = MIMEMultipart()
        message["From"] = sender_email or smtp_username
        message["To"] = to_email
        message["Subject"] = subject
        message.attach(MIMEText(body, "plain"))

        with open(resume_path, "rb") as f:
            attachment = MIMEApplication(f.read(), _subtype="pdf")
            attachment.add_header(
                "Content-Disposition",
                "attachment",
                filename=os.path.basename(resume_path),
            )
            message.attach(attachment)

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(smtp_username, smtp_password)
            server.send_message(message)

        # Gmail SMTP doesn't return a thread id; use a timestamp as a stable token.
        from datetime import datetime
        return f"smtp-{int(datetime.utcnow().timestamp())}"
    except Exception:
        return None
