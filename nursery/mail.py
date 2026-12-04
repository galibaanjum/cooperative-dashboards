"""Outgoing email.

With SMTP_HOST set, messages go out over SMTP (STARTTLS on port 587, or TLS from the start on port 465). Without it
(local use) they are printed to the server's output, so whoever runs the server can open sign-in and verification
links from the terminal. `python -m nursery test-email ADDRESS` checks the SMTP settings.

The sending account only sends. Replies go to CORRECTIONS_EMAIL (the person running the dashboard), so a requester who
answers an email reaches a person rather than an unread mailbox.
"""
import logging
import smtplib
from email.message import EmailMessage

from .config import settings

log = logging.getLogger("nursery.mail")


def send(to, subject, body):
    """Send or print an email. Delivery errors are logged rather than raised, so a mail problem never tells a visitor
    whether an address has an account."""
    if not settings().mail_configured:
        print(f"\n--- email to {to}: {subject}\n{body}\n---\n", flush=True)
        return
    try:
        deliver(to, subject, body)
    except (OSError, smtplib.SMTPException):
        log.exception("could not send email to %s", to)


def deliver(to, subject, body):
    """Send over SMTP, raising on any failure."""
    s = settings()
    smtp = s.smtp
    msg = EmailMessage()
    msg["From"] = smtp["sender"] or smtp["user"]
    msg["To"] = to
    if s.corrections_email:
        msg["Reply-To"] = s.corrections_email
    msg["Subject"] = " ".join(subject.split())  # a line break in a header would be refused
    msg.set_content(body)
    port = int(smtp["port"] or 587)
    connect = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    with connect(smtp["host"], port, timeout=20) as server:
        if port != 465:
            server.starttls()
        if smtp["user"]:
            server.login(smtp["user"], smtp["password"])
        server.send_message(msg)
