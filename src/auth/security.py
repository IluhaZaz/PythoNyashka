from datetime import datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

password_hasher = PasswordHash.recommended()

DUMMY_PASSWORD_HASH = password_hasher.hash("dummy-password")

class AuthConfig(BaseSettings):
    jwt_secret: SecretStr = Field(min_length=32)
    access_ttl_seconds: int = Field(default=900, gt=0)
    refresh_ttl_days: int = Field(default=30, gt=0)
    reset_code_ttl_minutes: int = Field(default=30, gt=0)
    reset_max_attempts: int = Field(default=5, gt=0)

    model_config = SettingsConfigDict(env_prefix="auth_")


class TokenService:
    def __init__(self, config: AuthConfig):
        self.config = config

    def create_access_token(
        self,
        user_id: str,
        profile_id: str,
        now: datetime,
    ) -> str:
        payload = {
            "sub": user_id,
            "profile_id": profile_id,
            "iat": now,
            "exp": now + timedelta(
                seconds=self.config.access_ttl_seconds,
            ),
            "iss": "auth",
            "aud": "bff",
            "token_use": "access",
        }

        return jwt.encode(
            payload,
            self.config.jwt_secret.get_secret_value(),
            algorithm="HS256",
        )

    def verify_access_token(self, token: str) -> dict[str, Any]:
        payload = jwt.decode(
            token,
            key=self.config.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer="auth",
            audience="bff",
            options={
                "require": [
                    "exp",
                    "iat",
                    "sub",
                    "iss",
                    "aud",
                    "token_use",
                ],
            },
        )

        if payload["token_use"] != "access":
            raise jwt.InvalidTokenError("Expected access token")

        if not isinstance(payload["sub"], str) or not payload["sub"]:
            raise jwt.InvalidTokenError("Invalid user ID")

        return payload
