from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.infrastructure.messaging.kafka.config import KafkaConfig
from src.infrastructure.messaging.kafka.producer import create_producer
from src.infrastructure.messaging.kafka.publisher import NotificationPublisher
from src.infrastructure.storage.postgresql.core import DBSession
from src.match.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    config = KafkaConfig()
    producer = create_producer(
        bootstrap_servers=config.bootstrap_servers,
        request_timeout_ms=5000,
    )
    app.state.notification_publisher = NotificationPublisher(producer, source="match")
    try:
        await producer.start()
        yield
    finally:
        try:
            await producer.stop()
        finally:
            await DBSession.kw["bind"].dispose()


app = FastAPI(
    title="Match Service API",
    description="Microservice responsible for finding matches and storing their history.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(router)
