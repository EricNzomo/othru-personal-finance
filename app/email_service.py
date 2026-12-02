import os
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv

load_dotenv()


def send_verification_email(
    recipient_email: str,
    verification_url: str,
) -> None:

    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_username = os.getenv("SMTP_USERNAME")
    smtp_password = os.getenv("SMTP_PASSWORD")
    email_from = os.getenv("EMAIL_FROM") or smtp_username

    if not smtp_username or not smtp_password or not email_from:
        raise RuntimeError(
            "Email service is not configured. Check the SMTP settings."
        )

    message = EmailMessage()
    message["Subject"] = "Verify your OTHRU Personal Finance account"
    message["From"] = email_from
    message["To"] = recipient_email

    message.set_content(
        "Welcome to OTHRU Personal Finance!\n\n"
        "Please verify your email address by opening this link:\n\n"
        f"{verification_url}\n\n"
        "If you did not create an OTHRU account, you can ignore this email."
    )

    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
        server.starttls()
        server.login(smtp_username, smtp_password)
        server.send_message(message)


def send_bill_reminder_email(
    recipient_email: str,
    bill_name: str,
    amount: float,
    due_date,
    reminder_type: str,
    days_remaining: int,
) -> None:

    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_username = os.getenv("SMTP_USERNAME")
    smtp_password = os.getenv("SMTP_PASSWORD")
    email_from = os.getenv("EMAIL_FROM") or smtp_username

    if not smtp_username or not smtp_password or not email_from:
        raise RuntimeError(
            "Email service is not configured. Check SMTP settings."
        )

    if reminder_type == "three_day":
        subject = f"Upcoming bill reminder: {bill_name}"
        status = "is due in 3 days"

    elif reminder_type == "due_today":
        subject = f"Bill due today: {bill_name}"
        status = "is due today"

    else:
        subject = f"Overdue bill reminder: {bill_name}"
        status = f"is overdue by {days_remaining} day(s)"

    message = EmailMessage()

    message["Subject"] = subject
    message["From"] = email_from
    message["To"] = recipient_email

    message.set_content(
        "Hello,\n\n"
        f"This is a reminder that your bill '{bill_name}' {status}.\n\n"
        f"Amount: KES {amount:,.2f}\n"
        f"Due date: {due_date.strftime('%d %B %Y')}\n\n"
        "You can open OTHRU Personal Finance to review and record "
        "your bill payment.\n\n"
        "Regards,\n"
        "OTHRU Personal Finance"
    )

    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
        server.starttls()
        server.login(smtp_username, smtp_password)
        server.send_message(message)
