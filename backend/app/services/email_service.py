import asyncio
import hashlib
import html
import logging
import secrets
import smtplib
from email.message import EmailMessage
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)


def generate_one_time_token() -> tuple[str, str]:
    """Generates a cryptographically random one-time token and its SHA-256 hex digest."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_one_time_token(raw_token)


def hash_one_time_token(raw_token: str) -> str:
    """Computes the SHA-256 hex digest for storing or looking up one-time auth tokens."""
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def _send_email_sync(to_email: str, subject: str, text_body: str, html_body: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    host = (settings.SMTP_HOST or "").strip()
    port = int(settings.SMTP_PORT)

    if settings.SMTP_USE_TLS and port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=10) as server:
            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=10) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()
            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)


async def send_email(to_email: str, subject: str, text_body: str, html_body: str) -> bool:
    """
    Sends a transactional email via configured SMTP / Mailpit server.
    No-ops gracefully when SMTP_HOST is unconfigured so dev workflows stay unblocked.
    """
    host = (getattr(settings, "SMTP_HOST", None) or "").strip()
    if not host:
        logger.info("SMTP_HOST not configured; skipped transactional email delivery (%s).", subject)
        return False

    try:
        await asyncio.to_thread(_send_email_sync, to_email, subject, text_body, html_body)
        return True
    except Exception as exc:
        logger.warning("Failed to deliver email (%s): %s", subject, type(exc).__name__)
        return False


async def send_verification_email(to_email: str, raw_token: str, name: Optional[str] = None) -> bool:
    frontend_base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    verify_url = f"{frontend_base}/verify-email?token={raw_token}"
    greeting = f"Hi {name}," if name else "Hi,"
    escaped_greeting = html.escape(greeting)
    escaped_url = html.escape(verify_url, quote=True)

    subject = "Verify your CodeBase AI account"
    text_body = (
        f"{greeting}\n\n"
        "Please verify your email address to activate your CodeBase AI account:\n"
        f"{verify_url}\n\n"
        "This verification link expires in 24 hours. If you did not create this account, you can ignore this email.\n"
    )
    html_body = (
        f"<p>{escaped_greeting}</p>"
        "<p>Please verify your email address to activate your CodeBase AI account:</p>"
        f'<p><a href="{escaped_url}">Verify Email Address</a></p>'
        "<p>This verification link expires in 24 hours. If you did not create this account, you can ignore this email.</p>"
    )
    return await send_email(to_email, subject, text_body, html_body)


async def send_password_reset_email(to_email: str, raw_token: str, name: Optional[str] = None) -> bool:
    frontend_base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    reset_url = f"{frontend_base}/forgot-password?token={raw_token}"
    greeting = f"Hi {name}," if name else "Hi,"
    escaped_greeting = html.escape(greeting)
    escaped_url = html.escape(reset_url, quote=True)

    subject = "Reset your CodeBase AI password"
    text_body = (
        f"{greeting}\n\n"
        "A password reset was requested for your CodeBase AI account. Use the link below to set a new password:\n"
        f"{reset_url}\n\n"
        "This link expires in 1 hour and can only be used once. If you did not request a reset, you can safely ignore this email.\n"
    )
    html_body = (
        f"<p>{escaped_greeting}</p>"
        "<p>A password reset was requested for your CodeBase AI account. Click the link below to set a new password:</p>"
        f'<p><a href="{escaped_url}">Reset Password</a></p>'
        "<p>This link expires in 1 hour and can only be used once. If you did not request a reset, you can safely ignore this email.</p>"
    )
    return await send_email(to_email, subject, text_body, html_body)
