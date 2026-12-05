"""Email SMTP integration with secure server-only Demo Mode logging (never leaks OTP to frontend)."""

from __future__ import annotations

from datetime import datetime
from email.message import EmailMessage
import smtplib
from pathlib import Path
from typing import Any

from config import Config


def is_smtp_configured() -> bool:
    Config.refresh_smtp_from_env()
    return bool(Config.SMTP_HOST and Config.SMTP_USER and Config.SMTP_PASSWORD)


def send_email(
    to_email: str,
    subject: str,
    body_text: str,
    attachment_path: Path | None = None,
) -> dict[str, Any]:
    """Send an email via SMTP, or log securely to server-side demo_mail.log if unconfigured."""
    Config.ensure_directories()

    if is_smtp_configured():
        sender_email = Config.SMTP_FROM_EMAIL
        if not sender_email or sender_email.endswith(".local"):
            sender_email = Config.SMTP_USER
        smtp_password = Config.SMTP_PASSWORD.replace(" ", "") if "gmail.com" in Config.SMTP_HOST.lower() else Config.SMTP_PASSWORD

        msg = EmailMessage()
        msg["From"] = f"NammaOps <{sender_email}>"
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(body_text)

        if attachment_path and attachment_path.exists():
            data = attachment_path.read_bytes()
            msg.add_attachment(
                data,
                maintype="application",
                subtype="pdf" if attachment_path.suffix.lower() == ".pdf" else "octet-stream",
                filename=attachment_path.name,
            )

        try:
            with smtplib.SMTP(Config.SMTP_HOST, Config.SMTP_PORT, timeout=10) as server:
                if Config.SMTP_USE_TLS:
                    server.starttls()
                server.login(Config.SMTP_USER, smtp_password)
                server.send_message(msg)
            return {
                "sent": True,
                "demo_mode": False,
                "message": f"Email sent via SMTP to {to_email}.",
            }
        except smtplib.SMTPAuthenticationError:
            return {
                "sent": False,
                "demo_mode": False,
                "error": "SMTP authentication failed. For Gmail, enable 2-Step Verification and use a 16-character App Password in .env (not your regular Gmail password).",
            }
        except Exception as exc:
            return {
                "sent": False,
                "demo_mode": False,
                "error": f"SMTP delivery error: {exc}",
            }

    # Demo Mode: record strictly on server log file, never return sensitive body/OTP in HTTP response.
    log_file = Config.LOG_DIR / "demo_mail.log"
    timestamp = datetime.now().isoformat(timespec="seconds")
    attach_note = f" | attachment={attachment_path.name}" if attachment_path else ""
    entry = f"[{timestamp}] TO={to_email} | SUBJECT={subject}{attach_note}\n{body_text}\n{'-' * 60}\n"
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(entry)

    return {
        "sent": True,
        "demo_mode": True,
        "message": f"Demo Mode (SMTP credentials not configured): email queued to server log for {to_email}.",
    }
