from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.messaging.kafka.publisher import NotificationPublisher
from src.infrastructure.storage.postgresql.core import DBSession
from src.match import usecase
from src.match.infrastructure.storage.postgresql.repository import MatchRepository


async def get_session() -> AsyncIterator[AsyncSession]:
    async with DBSession() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


def get_repository(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MatchRepository:
    return MatchRepository(session)


def get_notification_publisher(request: Request) -> NotificationPublisher:
    publisher: NotificationPublisher = request.app.state.notification_publisher
    return publisher


def get_next_match_uc(
    repo: Annotated[MatchRepository, Depends(get_repository)],
) -> usecase.GetNextMatch:
    return usecase.GetNextMatch(repository=repo)


def accept_match_uc(
    repo: Annotated[MatchRepository, Depends(get_repository)],
    publisher: Annotated[NotificationPublisher, Depends(get_notification_publisher)],
) -> usecase.AcceptMatch:
    return usecase.AcceptMatch(repository=repo, notification_publisher=publisher)


def reject_match_uc(
    repo: Annotated[MatchRepository, Depends(get_repository)],
) -> usecase.RejectMatch:
    return usecase.RejectMatch(repository=repo)


def get_match_history_uc(
    repo: Annotated[MatchRepository, Depends(get_repository)],
) -> usecase.GetMatchHistory:
    return usecase.GetMatchHistory(repository=repo)
