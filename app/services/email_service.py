from email.message import EmailMessage
from pathlib import Path

import aiosmtplib
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.config import settings

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "emails"

_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
)


async def send_email(to_email: str, subject: str, html_body: str) -> None:
    message = EmailMessage()
    message["From"] = f"{settings.smtp_from_name} <{settings.smtp_from_email}>"
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content("This email requires an HTML-capable client to view.")
    message.add_alternative(html_body, subtype="html")

    await aiosmtplib.send(
        message,
        hostname=settings.smtp_host,
        port=settings.smtp_port,
        start_tls=True,
        username=settings.smtp_username,
        password=settings.smtp_password,
    )


async def send_confirmation_email(to_email: str, full_name: str, code: str) -> None:
    template = _jinja_env.get_template("confirm_email.html")
    html = template.render(
        full_name=full_name,
        code=code,
        expire_minutes=settings.email_confirm_code_expire_minutes,
    )
    await send_email(to_email, "Confirm your BookMe account", html)


async def send_password_reset_email(to_email: str, full_name: str, code: str) -> None:
    template = _jinja_env.get_template("reset_password.html")
    html = template.render(
        full_name=full_name,
        code=code,
        expire_minutes=settings.password_reset_code_expire_minutes,
    )
    await send_email(to_email, "Reset your BookMe password", html)


async def send_email_change_email(to_email: str, full_name: str, code: str) -> None:
    template = _jinja_env.get_template("confirm_email_change.html")
    html = template.render(
        full_name=full_name,
        code=code,
        expire_minutes=settings.email_change_code_expire_minutes,
    )
    await send_email(to_email, "Confirm your new BookMe email", html)


async def send_booking_confirmed_email(to_email: str, **context) -> None:
    template = _jinja_env.get_template("booking_confirmed.html")
    html = template.render(**context)
    await send_email(to_email, f"Booking confirmed: {context['service_name']}", html)


async def send_booking_cancelled_email(to_email: str, **context) -> None:
    template = _jinja_env.get_template("booking_cancelled.html")
    html = template.render(**context)
    await send_email(to_email, f"Booking cancelled: {context['service_name']}", html)


async def send_booking_reminder_email(to_email: str, **context) -> None:
    template = _jinja_env.get_template("booking_reminder.html")
    html = template.render(**context)
    await send_email(to_email, f"Reminder: {context['service_name']} coming up", html)


async def send_waitlist_available_email(to_email: str, **context) -> None:
    template = _jinja_env.get_template("waitlist_available.html")
    html = template.render(**context)
    await send_email(to_email, f"A slot opened up for {context['service_name']}", html)
