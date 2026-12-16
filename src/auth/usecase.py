import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

from src.auth.domain.schemas import (
    AuthTokens,
    ChangePasswordRequest,
    LoginRequest,
    PasswordForgotRequest,
    PasswordResetConfirmRequest,
    RefreshTokenRequest,
    RegisterRequest,
)
from src.auth.infrastructure.storage.postgresql.repository import AuthRepository
from src.auth.security import DUMMY_PASSWORD_HASH, TokenService, password_hasher
from src.infrastructure.messaging.kafka.publisher import (
    NotificationPublisher,
    NotificationPublishError,
)


class Register:
    def __init__(
        self, repository: AuthRepository, notification_publisher: NotificationPublisher,
    ) -> None:
        self.repository = repository
        self.notification_publisher = notification_publisher

    async def execute(self, req: RegisterRequest) -> str:
        pass_hash = password_hasher.hash(req.password)

        id_ = await self.repository.register(
            email=req.email,
            profile_id=req.profile_id,
            pass_hash=pass_hash
        )

        await self.notification_publisher.publish(
            req.profile_id,
            "Добро пожаловать в PythoNyashka! Регистрация завершена.",
            email=req.email, subject="Добро пожаловать в PythoNyashka!",
        )

        return id_


class InvalidCredentialsError(Exception):
    pass


class Login:
    def __init__(
        self,
        repository: AuthRepository,
        token_service: TokenService,
    ):
        self.repository = repository
        self.token_service = token_service

    async def execute(self, req: LoginRequest) -> AuthTokens:
        user = await self.repository.get_user_by_email(req.email)

        if user is not None:
            stored_hash = user.password_hash
        else:
            stored_hash = DUMMY_PASSWORD_HASH

        is_valid = password_hasher.verify(req.password, stored_hash)

        if user is None or not is_valid:
            raise InvalidCredentialsError()

        now = datetime.now(timezone.utc)

        refresh_token = secrets.token_urlsafe(32)
        refresh_token_hash = hashlib.sha256(
            refresh_token.encode()
        ).hexdigest()

        access_token = self.token_service.create_access_token(
            user_id=user.id,
            profile_id=user.profile_id,
            now=now,
        )

        await self.repository.create_session(
            user_id=user.id,
            refresh_token_hash=refresh_token_hash,
            expires_at=now + timedelta(
                days=self.token_service.config.refresh_ttl_days,
            ),
            is_revoked=False
        )

        return AuthTokens(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=self.token_service.config.access_ttl_seconds,
        )

class InvalidSessionError(Exception):
    pass


class Logout:
    def __init__(
        self,
        repository: AuthRepository,
        token_service: TokenService,
    ):
        self.repository = repository
        self.token_service = token_service

    async def execute(
        self,
        req: RefreshTokenRequest,
        access_token: str,
    ) -> None:
        try:
            payload = self.token_service.verify_access_token(
                access_token,
            )
        except jwt.InvalidTokenError as exc:
            raise InvalidSessionError() from exc

        refresh_token_hash = hashlib.sha256(
            req.refresh_token.encode()
        ).hexdigest()

        session_found = await self.repository.revoke_session(
            user_id=payload["sub"],
            refresh_token_hash=refresh_token_hash,
        )

        if not session_found:
            raise InvalidSessionError()

class InvalidOldPasswordError(Exception):
    pass

class ChangePassword:
    def __init__(
            self,
            repository: AuthRepository,
            token_service: TokenService,
            notification_publisher: NotificationPublisher,
    ):
        self.repository = repository
        self.token_service = token_service
        self.notification_publisher = notification_publisher
        self.password_hasher = PasswordHash.recommended()

    async def execute(
            self,
            req: ChangePasswordRequest,
            access_token: str,
    ) -> None:
        try:
            payload = self.token_service.verify_access_token(
                access_token,
            )
        except jwt.InvalidTokenError as exc:
            raise InvalidCredentialsError() from exc

        user = await self.repository.get_user_by_id(
            payload["sub"],
        )

        if user is None:
            raise InvalidCredentialsError()

        previous_hash = user.password_hash

        is_valid = password_hasher.verify(req.old_password, previous_hash)

        if not is_valid:
            raise InvalidOldPasswordError()

        new_hash = self.password_hasher.hash(req.new_password)

        changed = await self.repository.change_password(
            user_id=user.id,
            previous_password_hash=previous_hash,
            new_password_hash=new_hash,
        )

        if not changed:
            raise InvalidOldPasswordError()

        await self.notification_publisher.publish(
            user.profile_id,
            "Ваш пароль успешно изменён.",
            email=user.email, subject="Изменение пароля PythoNyashka",
        )


class InvalidRefreshTokenError(Exception):
    pass


class Refresh:
    def __init__(
        self,
        repository: AuthRepository,
        token_service: TokenService,
    ):
        self.repository = repository
        self.token_service = token_service

    async def execute(self, req: RefreshTokenRequest) -> AuthTokens:
        old_hash = hashlib.sha256(
            req.refresh_token.encode()
        ).hexdigest()

        user = await self.repository.get_user_by_refresh_hash(old_hash)

        if user is None:
            raise InvalidRefreshTokenError()

        new_refresh_token = secrets.token_urlsafe(32)
        new_hash = hashlib.sha256(
            new_refresh_token.encode()
        ).hexdigest()

        access_token = self.token_service.create_access_token(
            user_id=user.id,
            profile_id=user.profile_id,
            now=datetime.now(timezone.utc),
        )

        rotated = await self.repository.rotate_refresh_token(
            old_hash=old_hash,
            new_hash=new_hash,
        )

        if not rotated:
            raise InvalidRefreshTokenError()

        return AuthTokens(
            access_token=access_token,
            refresh_token=new_refresh_token,
            expires_in=self.token_service.config.access_ttl_seconds,
        )


class PasswordResetUnavailableError(Exception):
    pass


class RequestPasswordReset:
    def __init__(
        self,
        repository: AuthRepository,
        notification_publisher: NotificationPublisher,
        token_service: TokenService,
    ) -> None:
        self.repository = repository
        self.notification_publisher = notification_publisher
        self.token_service = token_service

    async def execute(self, req: PasswordForgotRequest) -> None:
        user = await self.repository.get_user_by_email(req.email)
        if user is None:
            return

        code = f"{secrets.randbelow(1_000_000):06d}"
        code_hash = hashlib.sha256(code.encode()).hexdigest()
        expires_at = datetime.now(timezone.utc) + timedelta(
            minutes=self.token_service.config.reset_code_ttl_minutes,
        )
        await self.repository.create_password_reset_code(user.id, code_hash, expires_at)

        try:
            await self.notification_publisher.publish(
                user.profile_id,
                f"Код для сброса пароля: {code}. "
                f"Действует {self.token_service.config.reset_code_ttl_minutes} минут.",
                email=user.email,
                subject="Сброс пароля PythoNyashka",
                in_app=False,
                expires_at=expires_at,
            )
        except NotificationPublishError as exc:
            raise PasswordResetUnavailableError() from exc


class InvalidResetCodeError(Exception):
    pass


class ConfirmPasswordReset:
    def __init__(self, repository: AuthRepository, token_service: TokenService) -> None:
        self.repository = repository
        self.token_service = token_service

    async def execute(self, req: PasswordResetConfirmRequest) -> None:
        user = await self.repository.get_user_by_email(req.email)
        if user is None:
            raise InvalidResetCodeError()

        code = await self.repository.get_active_reset_code(user.id)
        if code is None or code.attempts >= self.token_service.config.reset_max_attempts:
            raise InvalidResetCodeError()

        code_hash = hashlib.sha256(req.code.encode()).hexdigest()
        if not hmac.compare_digest(code.code_hash, code_hash):
            await self.repository.record_reset_attempt(code.id)
            raise InvalidResetCodeError()

        new_password_hash = password_hasher.hash(req.new_password)
        if not await self.repository.consume_code_and_reset_password(
            code.id, user.id, new_password_hash,
        ):
            raise InvalidResetCodeError()
