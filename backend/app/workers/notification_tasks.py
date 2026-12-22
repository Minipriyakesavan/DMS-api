from __future__ import annotations
import smtplib
from email.mime.text import MIMEText
import structlog

from app.workers.celery_app import celery_app
from app.config import settings

logger = structlog.get_logger()


@celery_app.task(queue="notifications")
def send_email_notification_task(to_email: str, subject: str, body: str):
    if not settings.smtp_host:
        logger.info("email.skipped", reason="SMTP not configured")
        return
    try:
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"] = settings.email_from
        msg["To"] = to_email
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port) as smtp:
            if settings.smtp_user:
                smtp.starttls()
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.sendmail(settings.email_from, [to_email], msg.as_string())
        logger.info("email.sent", to=to_email, subject=subject)
    except Exception as e:
        logger.error("email.failed", to=to_email, error=str(e))


@celery_app.task(queue="notifications")
def create_in_app_notification_task(user_id: str, notification_type: str, title: str, body: str, metadata: dict):
    import asyncio
    async def run():
        from app.database import AsyncSessionLocal
        from app.models.notification import Notification
        async with AsyncSessionLocal() as db:
            n = Notification(
                user_id=user_id, type=notification_type,
                title=title, body=body, extra_data=metadata or {}
            )
            db.add(n)
            await db.commit()
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(run())
    finally:
        loop.close()