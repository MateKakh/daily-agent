"""Fetch unread mail from Gmail over IMAP, plus an offline simulator for testing."""
import email as email_lib
import email.header
import imaplib
from dataclasses import dataclass
from datetime import timezone


@dataclass
class Mail:
    uid: str
    from_addr: str
    subject: str
    body: str
    received_at: str

    def as_text(self):
        return f"From: {self.from_addr}\nSubject: {self.subject}\n\n{self.body}"


def _decode(value):
    if value is None:
        return ""
    parts = email.header.decode_header(value)
    return " ".join(
        text.decode(charset or "utf-8", errors="replace") if isinstance(text, bytes) else text
        for text, charset in parts)


def _body_text(msg):
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in (
                    part.get("Content-Disposition") or ""):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8",
                                          errors="replace")
        return "(no plain-text part; subject only)"
    payload = msg.get_payload(decode=True)
    return payload.decode(msg.get_content_charset() or "utf-8", errors="replace") if payload else ""


def fetch_unread(limit=25):
    from .. import config
    conn = imaplib.IMAP4_SSL("imap.gmail.com")
    try:
        conn.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
        conn.select("INBOX", readonly=True)
        status, data = conn.uid("search", None, "UNSEEN")
        if status != "OK":
            raise RuntimeError(f"IMAP search failed: {status}")
        mails = []
        for uid in reversed(data[0].split()[-limit:]):
            status, msg_data = conn.uid("fetch", uid, "(RFC822)")
            if status != "OK" or msg_data[0] is None:
                continue
            msg = email_lib.message_from_bytes(msg_data[0][1])
            dt = email_lib.utils.parsedate_to_datetime(msg.get("Date"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            mails.append(Mail(uid.decode(), _decode(msg.get("From")),
                              _decode(msg.get("Subject")),
                              _body_text(msg).strip()[:8000], dt.isoformat()))
        return mails
    finally:
        conn.logout()


def send_mail(to, subject, body):
    """Send a plain-text email through Gmail SMTP. Requires .env credentials."""
    import smtplib
    from email.mime.text import MIMEText

    from .. import config
    msg = MIMEText(body, "plain")
    msg["Subject"] = subject
    msg["From"] = config.GMAIL_ADDRESS
    msg["To"] = to
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
        smtp.send_message(msg)
    from ..log import log
    log("email sent:", f"{subject} -> {to}")


_SEEDS = [
    ("client@acmecorp.com", "Meeting request: project kickoff Thursday 10am",
     "Hi,\n\nCould we do the project kickoff this Thursday at 10:00? I have 45 minutes\n"
     "blocked and the room is available. Please confirm so I can send the invite.\n\n"
     "Best, Elena Reyes, Acme Corp", "2024-06-10T09:12:00+00:00"),
    ("newsletter@chosenbooks.com", "Your weekly book picks",
     "Top picks this week:\n- 'The Timeless Way of Building' - now 30% off\n"
     "- 'Thinking in Systems' - restocked", "2024-06-10T07:00:00+00:00"),
    ("hanna@example.com", "Dinner Saturday 19:00 at Vesuvio?",
     "Hi! Let's finally do that dinner.\n\nSaturday 19:00 at Vesuvio Italian on Maple Street? "
     "They have a table free\nuntil 14:00 today, after that it's risky.",
     "2024-06-10T11:40:00+00:00"),
    ("billing@cloudhost.io", "Invoice #4471 - payment successful",
     "Your invoice for June (EUR 29.00) was paid successfully. No action needed.",
     "2024-06-10T03:05:00+00:00"),
    ("reminder@dentist-care.com", "Dentist appointment reminder",
     "This is a reminder of your dental check-up on Tuesday, 18 June at 14:30,\n"
     "Maple Dental Clinic. Reply CANCEL within 24h to change.",
     "2024-06-09T16:00:00+00:00"),
]


def fetch_simulated():
    return [Mail(uid=f"sim{i}", from_addr=f, subject=s, body=b, received_at=d)
            for i, (f, s, b, d) in enumerate(_SEEDS)]
