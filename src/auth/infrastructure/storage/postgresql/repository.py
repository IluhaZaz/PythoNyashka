from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.infrastructure.storage.postgresql.models import PasswordResetCode, Session, User


class AuthRepository:
    def __init__(self, session: AsyncSession):
        self.session: AsyncSession = session

    async def register(self, email: str, pass_hash: str, profile_id: str) -> str:
        user = User(
            email=email,
            password_hash=pass_hash,
            profile_id=profile_id
        )
        self.session.add(user)
        await self.session.flush()
        await self.session.commit()

        return user.id

    async def get_user_by_email(self, email: str) -> User | None:
        query = select(User).where(User.email == email)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def create_session(
            self,
            user_id: str,
            refresh_token_hash: str,
            expires_at: datetime,
            is_revoked: bool
    ) -> None:
        session = Session(
            user_id=user_id,
            refresh_token_hash=refresh_token_hash,
            expires_at=expires_at,
            is_revoked=is_revoked,
        )

        self.session.add(session)
        await self.session.commit()

    async def revoke_session(
            self,
            user_id: str,
            refresh_token_hash: str,
    ) -> bool:
        query = (
            update(Session)
            .where(
                Session.user_id == user_id,
                Session.refresh_token_hash == refresh_token_hash,
            )
            .values(is_revoked=True)
            .returning(Session.id)
        )

        result = await self.session.execute(query)
        session_id = result.scalar_one_or_none()

        if session_id is None:
            return False

        await self.session.commit()
        return True

    async def get_user_by_id(self, user_id: str) -> User | None:
        return await self.session.get(User, user_id)

    async def change_password(
            self,
            user_id: str,
            previous_password_hash: str,
            new_password_hash: str,
    ) -> bool:
        query = (
            update(User)
            .where(
                User.id == user_id
            )
            .values(password_hash=new_password_hash)
            .returning(User.id)
        )

        result = await self.session.execute(query)

        if result.scalar_one_or_none() is None:
            return False

        await self.session.execute(
            update(Session)
            .where(Session.user_id == user_id)
            .values(is_revoked=True)
        )
        await self.session.commit()
        return True

    async def get_user_by_refresh_hash(
            self,
            refresh_token_hash: str,
    ) -> User | None:
        query = (
            select(User)
            .join(Session, Session.user_id == User.id)
            .where(
                Session.refresh_token_hash == refresh_token_hash,
                Session.is_revoked.is_(False),
                Session.expires_at > datetime.now(timezone.utc),
            )
        )

        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def rotate_refresh_token(
            self,
            old_hash: str,
            new_hash: str,
    ) -> bool:
        query = (
            update(Session)
            .where(
                Session.refresh_token_hash == old_hash,
                Session.is_revoked.is_(False),
                Session.expires_at > datetime.now(timezone.utc),
            )
            .values(refresh_token_hash=new_hash)
            .returning(Session.id)
        )

        result = await self.session.execute(query)

        if result.scalar_one_or_none() is None:
            return False

        await self.session.commit()
        return True


    async def create_password_reset_code(
        self, user_id: str, code_hash: str, expires_at: datetime,
    ) -> None:
        await self.session.execute(
            update(PasswordResetCode)
            .where(
                PasswordResetCode.user_id == user_id,
                PasswordResetCode.used.is_(False),
            )
            .values(used=True)
        )
        self.session.add(PasswordResetCode(
            user_id=user_id, code_hash=code_hash, expires_at=expires_at,
        ))
        await self.session.commit()

    async def get_active_reset_code(
        self, user_id: str,
    ) -> PasswordResetCode | None:
        query = (
            select(PasswordResetCode)
            .where(
                PasswordResetCode.user_id == user_id,
                PasswordResetCode.used.is_(False),
                PasswordResetCode.expires_at > datetime.now(timezone.utc),
            )
            .order_by(PasswordResetCode.created_at.desc())
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def record_reset_attempt(self, code_id: str) -> None:
        await self.session.execute(
            update(PasswordResetCode)
            .where(PasswordResetCode.id == code_id)
            .values(attempts=PasswordResetCode.attempts + 1)
        )
        await self.session.commit()

    async def consume_code_and_reset_password(
        self, code_id: str, user_id: str, new_password_hash: str,
    ) -> bool:
        consumed = await self.session.execute(
            update(PasswordResetCode)
            .where(
                PasswordResetCode.id == code_id,
                PasswordResetCode.used.is_(False),
            )
            .values(used=True)
            .returning(PasswordResetCode.id)
        )
        if consumed.scalar_one_or_none() is None:
            return False

        await self.session.execute(
            update(User)
            .where(User.id == user_id)
            .values(password_hash=new_password_hash)
            .returning(User.id)
        )
        await self.session.execute(
            update(Session)
            .where(Session.user_id == user_id)
            .values(is_revoked=True)
        )
        await self.session.commit()
        return True
