from __future__ import annotations
import structlog

logger = structlog.get_logger()


class NotificationService:
    """
    High-level notification dispatcher.
    Delegates delivery to Celery tasks — API responses stay non-blocking.
    """

    def notify_user(
        self,
        user_id: str,
        notification_type: str,
        title: str,
        body: str,
        metadata: dict | None = None,
    ) -> None:
        try:
            from app.workers.notification_tasks import create_in_app_notification_task
            create_in_app_notification_task.delay(
                user_id=user_id,
                notification_type=notification_type,
                title=title,
                body=body,
                metadata=metadata or {},
            )
        except Exception as e:
            logger.warning("notification.queue_failed", error=str(e))

    def send_email(self, to_email: str, subject: str, body: str) -> None:
        try:
            from app.workers.notification_tasks import send_email_notification_task
            send_email_notification_task.delay(to_email=to_email, subject=subject, body=body)
        except Exception as e:
            logger.warning("email.queue_failed", to=to_email, error=str(e))

    def document_processed(self, user_id: str, document_name: str, success: bool) -> None:
        status = "indexed successfully" if success else "failed processing"
        self.notify_user(
            user_id=user_id,
            notification_type="document.processed",
            title=f"Document {status}",
            body=f'"{document_name}" has been {status}.',
            metadata={"document_name": document_name, "success": success},
        )

    def document_upload_failed(self, user_id: str, document_name: str, reason: str) -> None:
        self.notify_user(
            user_id=user_id,
            notification_type="document.upload_failed",
            title="Document upload failed",
            body=f'Failed to upload "{document_name}": {reason}',
            metadata={"document_name": document_name, "reason": reason},
        )
