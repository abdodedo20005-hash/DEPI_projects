"""Email sender interface and the two implementations.

`get_email_sender()` is the only place that decides which one is used, so the API never hard-codes it:
  EMAIL_SENDER=console  (default) prints the booking to the console: nothing leaves the machine, good for demos and tests
  EMAIL_SENDER=gmail    sends a real message over SMTP with GMAIL_USER + GMAIL_APP_PASSWORD (Google app password)
An email failure is never allowed to undo a booking: the caller logs it and keeps the booking.
"""
import smtplib
from abc import ABC, abstractmethod
from email.message import EmailMessage

from app.config import settings

BRAND = "TawzeefAI"


class EmailSender(ABC):
    @abstractmethod
    def send_booking(self, recipient: str, start_at: str, end_at: str) -> None:
        raise NotImplementedError


class ConsoleEmailSender(EmailSender):
    def send_booking(self, recipient: str, start_at: str, end_at: str) -> None:
        print(f"INTERVIEW_EMAIL to={recipient} start={start_at} end={end_at}")


class GmailEmailSender(EmailSender):
    def __init__(self, host: str = "", port: int | None = None, user: str = "", app_password: str = ""):
        self.host = host or settings.gmail_smtp_host
        self.port = port or settings.gmail_smtp_port
        self.user = user or settings.gmail_user
        self.app_password = app_password or settings.gmail_app_password

    def send_booking(self, recipient: str, start_at: str, end_at: str) -> None:
        if not self.user or not self.app_password:
            raise RuntimeError("Gmail credentials are not configured")
        message = EmailMessage()
        message["Subject"] = f"Your {BRAND} interview is booked"
        message["From"] = self.user
        message["To"] = recipient
        message.set_content(
            f"Hello,\n\nYour interview is booked.\n\nStart: {start_at}\nEnd: {end_at}\n\n"
            f"You can see the booking and your application status at any time in {BRAND}.\n\n"
            f"Please reply to this email if the time does not work for you.\n\n{BRAND}"
        )
        message.add_alternative(
            f"""<div style="font-family:system-ui,Segoe UI,Arial,sans-serif;color:#0f172a">
  <h2 style="margin:0 0 12px">{BRAND}: interview booked</h2>
  <p>Your interview is confirmed.</p>
  <table cellpadding="6" style="border-collapse:collapse;border:1px solid #e2e8f0">
    <tr><td style="color:#64748b">Start</td><td><strong>{start_at}</strong></td></tr>
    <tr><td style="color:#64748b">End</td><td><strong>{end_at}</strong></td></tr>
  </table>
  <p style="color:#64748b;font-size:13px">You can see this booking and your status in {BRAND}. Reply if the time does not work for you.</p>
</div>""",
            subtype="html",
        )
        with smtplib.SMTP(self.host, self.port, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(self.user, self.app_password)
            smtp.send_message(message)


def get_email_sender() -> EmailSender:
    """Pick the sender from configuration. Unknown values fall back to console (never crash a booking)."""
    choice = (settings.email_sender or "console").strip().lower()
    if choice == "gmail":
        return GmailEmailSender()
    return ConsoleEmailSender()
