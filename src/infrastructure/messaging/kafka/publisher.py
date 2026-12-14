import asyncio
import logging
from datetime import datetime
from uuid import UUID

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError

from src.infrastructure.messaging.kafka.events import NotificationEvent, NotificationSource

logger = logging.getLogger(__name__)


class NotificationPublishError(Exception):
    pass


class NotificationPublisher:
    def __init__(self, producer: AIOKafkaProducer, source: NotificationSource) -> None:
        self.producer = producer
        self.source = source

    async def publish(
        self,
        profile_id: str,
        text: str,
        *,
        email: str | None = None,
        subject: str = "PythoNyashka",
        in_app: bool = True,
        expires_at: datetime | None = None,
    ) -> None:
        try:
            event = NotificationEvent(
                source=self.source,
                profile_id=UUID(profile_id),
                text=text,
                email=email,
                subject=subject,
                in_app=in_app,
                expires_at=expires_at,
            )
            await asyncio.wait_for(
                self.producer.send_and_wait(
                    "notification.events",
                    value=event.model_dump_json().encode("utf-8"),
                    key=str(event.profile_id).encode("utf-8"),
                ),
                timeout=5.0,
            )
        except (KafkaError, TimeoutError, ValueError) as exc:
            logger.exception(
                "Failed to publish %s notification for profile %s; changes remain committed",
                self.source,
                profile_id,
            )
            if self.source == "security":
                raise NotificationPublishError("Security notification was not published") from exc
