"""Transactional email (password reset) over SMTP. Disabled unless SMTP_HOST and SMTP_FROM are set."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings

log = logging.getLogger(__name__)


def send_password_reset(to_email: str, reset_url: str) -> bool:
    settings = get_settings()
    if not settings.smtp_configured:
        if not settings.is_production:
            # Development convenience only: the link is printed to the server console, never returned
            # in an HTTP response.
            log.warning("SMTP not configured - password reset link for %s: %s", to_email, reset_url)
        return False
    message = EmailMessage()
    message["Subject"] = f"Reset your {settings.app_name} password"
    message["From"] = settings.smtp_from
    message["To"] = to_email
    message.set_content(
        f"A password reset was requested for your {settings.app_name} account.\n\n"
        f"Open this link within {settings.password_reset_minutes} minutes to choose a new password:\n"
        f"{reset_url}\n\nIf you did not request this, you can ignore this email."
    )
    try:
        with smtplib.SMTP(settings.smtp_host or "", settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username and settings.smtp_password:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException):
        log.exception("failed to send password reset email")
        return False
