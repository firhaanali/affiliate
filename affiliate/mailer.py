from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from config.settings import settings

TIMEOUT_S = 30


def recipients() -> list[str]:
    return [x.strip() for x in settings.email_to.split(",") if x.strip()]


def enabled() -> bool:
    return bool(settings.smtp_host.strip() and recipients())


def send_email(subject: str, body: str) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.email_from.strip() or settings.smtp_user.strip()
    message["To"] = ", ".join(recipients())
    message.set_content(body)
    host, port = settings.smtp_host.strip(), settings.smtp_port
    context = ssl.create_default_context()
    smtp = (smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_S, context=context) if port == 465
            else smtplib.SMTP(host, port, timeout=TIMEOUT_S))
    with smtp:
        if port != 465:
            smtp.starttls(context=context)
        if settings.smtp_user.strip():
            smtp.login(settings.smtp_user.strip(), settings.smtp_password)
        smtp.send_message(message)
