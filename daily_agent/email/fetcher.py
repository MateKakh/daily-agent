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
        conn.select("INBOX", readonly=True)  # mails stay unread, so every run re-checks recent mail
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
