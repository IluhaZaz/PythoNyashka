from src.infrastructure.messaging.kafka.publisher import NotificationPublisher
from src.match.domain.schemas import MatchGet, MatchHistoryItem, SwipeDecision
from src.match.infrastructure.storage.postgresql.repository import (
    CandidateFilters,
    MatchRepository,
    ProfileSnapshot,
)


class MatchNotFoundError(Exception):
    pass


def liked_verb(gender: str) -> str:
    return "лайкнула" if gender == "female" else "лайкнул"


class GetNextMatch:
    def __init__(self, repository: MatchRepository):
        self.repository = repository

    async def execute(
        self,
        profile_id: str,
        *,
        age_min: int | None = None,
        age_max: int | None = None,
        tags: list[str] | None = None,
        gender: str | None = None,
    ) -> MatchGet:
        if not await self.repository.lock_profile(profile_id):
            raise MatchNotFoundError("Profile not found")

        filters = CandidateFilters(age_min=age_min, age_max=age_max, tags=tags, gender=gender)
        pending = await self.repository.get_pending_match(profile_id, filters)
        if pending is not None:
            return pending

        target_profile_id = await self.repository.find_candidate(profile_id, filters)
        if target_profile_id is None:
            raise MatchNotFoundError("No more profiles available for matching")

        return await self.repository.create_match(
            initiator_id=profile_id,
            target_id=target_profile_id,
        )


class AcceptMatch:
    def __init__(
        self, repository: MatchRepository, notification_publisher: NotificationPublisher,
    ) -> None:
        self.repository = repository
        self.notification_publisher = notification_publisher

    async def execute(self, match_id: str, profile_id: str) -> None:
        outcome = await self.repository.update_decision(
            match_id, profile_id, SwipeDecision.like,
        )
        if outcome is None:
            raise MatchNotFoundError("Match not found or unauthorized")
        if not outcome.changed or outcome.peer_id is None:
            return

        snapshots = await self.repository.get_profile_snapshots({profile_id, outcome.peer_id})
        me = snapshots.get(profile_id)
        other = snapshots.get(outcome.peer_id)
        if me is None or other is None:
            return

        if outcome.matched:
            await self._notify_match(me, other)
        else:
            await self._notify_like(liker=me, target=other)

    async def _notify_like(self, liker: ProfileSnapshot, target: ProfileSnapshot) -> None:
        text = f"{liker.name} {liker.surname} {liked_verb(liker.gender)} вас"
        await self.notification_publisher.publish(target.id, text)

    async def _notify_match(self, me: ProfileSnapshot, other: ProfileSnapshot) -> None:
        subject = "У вас мэтч в PythoNyashka"
        await self.notification_publisher.publish(
            me.id,
            f"У вас взаимная симпатия с {other.name} {other.surname}!",
            email=me.email,
            subject=subject,
        )
        await self.notification_publisher.publish(
            other.id,
            f"У вас взаимная симпатия с {me.name} {me.surname}!",
            email=other.email,
            subject=subject,
        )


class RejectMatch:
    def __init__(self, repository: MatchRepository):
        self.repository = repository

    async def execute(self, match_id: str, profile_id: str) -> None:
        outcome = await self.repository.update_decision(
            match_id, profile_id, SwipeDecision.dislike,
        )
        if outcome is None:
            raise MatchNotFoundError("Match not found or unauthorized")


class GetMatchHistory:
    def __init__(self, repository: MatchRepository):
        self.repository = repository

    async def execute(
        self, profile_id: str, offset: int = 0, limit: int = 10,
    ) -> list[MatchHistoryItem]:
        return await self.repository.get_history(profile_id, offset, limit)
