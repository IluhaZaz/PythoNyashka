from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.match.domain.schemas import (
    MatchGet,
    MatchHistoryItem,
    MatchSwipe,
    SwipeDecision,
    match_status,
)
from src.match.domain.scoring import score_candidate
from src.match.infrastructure.storage.postgresql.models import Match
from src.profile.infrastructure.storage.postgresql.models import Profile

SWIPE_BY_DECISION: dict[str, MatchSwipe] = {
    SwipeDecision.like.value: "like",
    SwipeDecision.dislike.value: "dislike",
}


@dataclass(frozen=True)
class SwipeOutcome:
    peer_id: str | None
    matched: bool
    changed: bool


@dataclass(frozen=True)
class ProfileSnapshot:
    id: str
    name: str
    surname: str
    gender: str
    email: str


@dataclass(frozen=True, kw_only=True)
class CandidateFilters:
    age_min: int | None
    age_max: int | None
    tags: list[str] | None
    gender: str | None

    def conditions(self) -> list[ColumnElement[bool]]:
        conditions: list[ColumnElement[bool]] = []
        if self.age_min is not None:
            conditions.append(Profile.age >= self.age_min)
        if self.age_max is not None:
            conditions.append(Profile.age <= self.age_max)
        if self.gender is not None:
            conditions.append(Profile.gender == self.gender)
        if self.tags:
            conditions.append(Profile.tags.contains(self.tags))
        return conditions


class MatchRepository:
    def __init__(self, session: AsyncSession):
        self.session: AsyncSession = session

    async def lock_profile(self, profile_id: str) -> bool:
        query = select(Profile.id).where(Profile.id == profile_id).with_for_update()
        return await self.session.scalar(query) is not None

    async def get_pending_match(
        self, profile_id: str, filters: CandidateFilters,
    ) -> MatchGet | None:
        query = (
            select(Match)
            .join(Profile, Profile.id == Match.target_profile_id)
            .where(
                Match.initiator_profile_id == profile_id,
                Match.decision == SwipeDecision.pending.value,
                *filters.conditions(),
            )
            .order_by(Match.created_at, Match.id)
            .limit(1)
        )
        match = await self.session.scalar(query)
        if match is None:
            return None
        return self._to_response(match, other_decision=None)

    async def find_candidate(self, profile_id: str, filters: CandidateFilters) -> str | None:
        me = await self.session.get(Profile, profile_id)
        if me is None:
            return None

        seen = select(Match.target_profile_id).where(Match.initiator_profile_id == profile_id)
        query = select(Profile.id, Profile.age, Profile.tags).where(
            Profile.id != profile_id,
            Profile.id.not_in(seen),
            *filters.conditions(),
        )
        rows = (await self.session.execute(query)).all()
        if not rows:
            return None

        incoming_likers = set(
            (
                await self.session.execute(
                    select(Match.initiator_profile_id).where(
                        Match.target_profile_id == profile_id,
                        Match.decision == SwipeDecision.like.value,
                    )
                )
            ).scalars()
        )

        best = min(
            rows,
            key=lambda row: (
                -score_candidate(
                    me_tags=me.tags,
                    me_age=me.age,
                    candidate_tags=row.tags,
                    candidate_age=row.age,
                    has_incoming_like=row.id in incoming_likers,
                ),
                row.id,
            ),
        )
        return str(best.id)

    async def create_match(self, initiator_id: str, target_id: str) -> MatchGet:
        new_match = Match(
            initiator_profile_id=initiator_id,
            target_profile_id=target_id,
        )
        self.session.add(new_match)
        await self.session.commit()
        return self._to_response(new_match, other_decision=None)

    async def update_decision(
        self, match_id: str, profile_id: str, decision: SwipeDecision,
    ) -> SwipeOutcome | None:
        if not await self.lock_profile(profile_id):
            return None

        match = await self.session.get(Match, match_id)
        if match is None:
            return None

        matched = False
        changed = False
        peer_id: str | None

        if match.initiator_profile_id == profile_id:
            peer_id = match.target_profile_id
            changed = (
                decision == SwipeDecision.like
                and match.decision == SwipeDecision.pending.value
            )
            match.decision = decision.value
            if changed:
                matched = await self._has_reciprocal_like(peer_id, profile_id)
        elif match.target_profile_id == profile_id and match.decision == SwipeDecision.like:
            if not await self._answer_incoming(profile_id, match.initiator_profile_id, decision):
                return None
            peer_id = match.initiator_profile_id
        else:
            return None

        await self.session.commit()
        return SwipeOutcome(peer_id=peer_id, matched=matched, changed=changed)

    async def _has_reciprocal_like(self, initiator_id: str, target_id: str) -> bool:
        query = (
            select(Match.id)
            .where(
                Match.initiator_profile_id == initiator_id,
                Match.target_profile_id == target_id,
                Match.decision == SwipeDecision.like.value,
            )
            .limit(1)
        )
        return await self.session.scalar(query) is not None

    async def get_profile_snapshots(self, profile_ids: set[str]) -> dict[str, ProfileSnapshot]:
        query = select(Profile).where(Profile.id.in_(profile_ids))
        result = await self.session.execute(query)
        return {
            profile.id: ProfileSnapshot(
                id=profile.id,
                name=profile.name,
                surname=profile.surname,
                gender=profile.gender,
                email=profile.email,
            )
            for profile in result.scalars()
        }

    async def _answer_incoming(
        self, profile_id: str, sender_id: str, decision: SwipeDecision,
    ) -> bool:
        query = (
            select(Match)
            .where(
                Match.initiator_profile_id == profile_id,
                Match.target_profile_id == sender_id,
            )
            .order_by(
                (Match.decision != SwipeDecision.pending.value).desc(),
                Match.created_at.desc(),
                Match.id.desc(),
            )
            .limit(1)
        )
        answer = await self.session.scalar(query)
        if answer is None:
            self.session.add(Match(
                initiator_profile_id=profile_id,
                target_profile_id=sender_id,
                decision=decision.value,
            ))
        elif answer.decision == SwipeDecision.pending:
            answer.decision = decision.value
        else:
            return bool(answer.decision == decision)

        return True

    async def get_history(
        self, profile_id: str, offset: int = 0, limit: int = 10,
    ) -> list[MatchHistoryItem]:
        reciprocal = aliased(Match)
        other_decision = (
            select(reciprocal.decision)
            .where(
                reciprocal.initiator_profile_id == Match.target_profile_id,
                reciprocal.target_profile_id == Match.initiator_profile_id,
                reciprocal.decision != SwipeDecision.pending.value,
            )
            .order_by(reciprocal.created_at.desc(), reciprocal.id.desc())
            .limit(1)
            .scalar_subquery()
        )
        query = (
            select(Match, other_decision)
            .where(or_(
                and_(
                    Match.initiator_profile_id == profile_id,
                    Match.decision != SwipeDecision.pending.value,
                ),
                and_(
                    Match.target_profile_id == profile_id,
                    Match.decision == SwipeDecision.like.value,
                    other_decision.is_(None),
                ),
            ))
            .order_by(Match.created_at.desc(), Match.id.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(query)
        return [
            MatchHistoryItem(
                **self._to_response(match, other_decision).model_dump(),
                my_swipe=(
                    SWIPE_BY_DECISION.get(match.decision)
                    if match.initiator_profile_id == profile_id else None
                ),
            )
            for match, other_decision in result
        ]

    @staticmethod
    def _to_response(match: Match, other_decision: str | None) -> MatchGet:
        return MatchGet(
            id=match.id,
            initiator_profile_id=match.initiator_profile_id,
            target_profile_id=match.target_profile_id,
            status=match_status(match.decision, other_decision),
            created_at=match.created_at,
        )
