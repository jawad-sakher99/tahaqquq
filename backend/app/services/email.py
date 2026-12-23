import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import get_settings

_TIMEOUT_SECONDS = 10


def send_email(to: str, subject: str, body: str) -> None:
    """Sends plain text. Raises OSError (smtplib's errors included) when the server does not accept it.

    Those errors can contain the address, so log their type only.
    """
    settings = get_settings()
    if settings.demo_mode:
        return  # the routes that send email are closed too; this also covers the ones added later
    message = EmailMessage()
    message["From"] = settings.email_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=_TIMEOUT_SECONDS) as smtp:
        if settings.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
        smtp.send_message(message)
