import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, create_autospec
from uuid import UUID, uuid4

import jwt
import pytest
from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from src.auth import dependencies
from src.auth.infrastructure.storage.postgresql.models import PasswordResetCode, Session, User
from src.auth.infrastructure.storage.postgresql.repository import AuthRepository
from src.auth.main import app
from src.auth.security import password_hasher
from src.infrastructure.messaging.kafka.publisher import NotificationPublisher
from tests.helpers import (
    OTHER_PROFILE_ID,
    PROFILE_ID,
    USER_ID,
    assert_no_content,
    assert_unauthorized,
    assert_validation_error,
)

pytestmark = pytest.mark.anyio

CREDENTIALS = {"email": "ada@example.com", "password": "first-test-password"}
PASSWORD_CHANGE = {"old_password": CREDENTIALS["password"], "new_password": "new-test-password"}


@pytest.fixture
def producer():
    return create_autospec(AIOKafkaProducer, instance=True)


@pytest.fixture
async def client(service_client, monkeypatch, producer, jwt_secret):
    monkeypatch.setattr(
        app.state, "notification_publisher", NotificationPublisher(producer, source="auth"),
        raising=False,
    )
    monkeypatch.setattr(
        app.state, "security_notification_publisher",
        NotificationPublisher(producer, source="security"), raising=False,
    )
    async with service_client(app, dependencies) as http:
        yield http


@pytest.fixture(scope="module")
def password_hash():
    return password_hasher.hash(CREDENTIALS["password"])


@pytest.fixture
async def registered_user(db_sessions, password_hash):
    async with db_sessions() as session:
        session.add(
            User(
                id=USER_ID,
                profile_id=PROFILE_ID,
                email=CREDENTIALS["email"],
                password_hash=password_hash,
            )
        )
        await session.commit()


@pytest.fixture
async def tokens(client, registered_user):
    response = await client.post("/auth/login", json=CREDENTIALS)
    assert response.status_code == 200, response.text
    return response.json()


def authorization(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def test_register_hashes_password_and_publishes_notification(client, db_sessions, producer):
    response = await client.post("/auth/register", json={**CREDENTIALS, "profile_id": PROFILE_ID})

    assert response.status_code == 201, response.text
    user_id = response.json()["user_id"]
    UUID(user_id)
    async with db_sessions() as session:
        user = await session.get(User, user_id)
        assert user.profile_id == PROFILE_ID
        assert user.email == CREDENTIALS["email"]
        assert user.password_hash != CREDENTIALS["password"]
        assert password_hasher.verify(CREDENTIALS["password"], user.password_hash)

    producer.send_and_wait.assert_awaited_once()
    args = producer.send_and_wait.await_args
    assert args.args == ("notification.events",)
    assert args.kwargs["key"] == PROFILE_ID.encode()
    event = json.loads(args.kwargs["value"])
    assert (event["source"], event["profile_id"], event["email"]) == (
        "auth",
        PROFILE_ID,
        CREDENTIALS["email"],
    )
    assert event["text"]
    assert "password" not in event


@pytest.mark.xfail(
    strict=True,
    raises=IntegrityError,
    reason="Auth OpenAPI documents 400, but duplicate email raises an uncaught IntegrityError",
)
async def test_register_rejects_duplicate_email(client, registered_user):
    response = await client.post(
        "/auth/register",
        json={**CREDENTIALS, "profile_id": OTHER_PROFILE_ID},
    )
    assert response.status_code == 400, response.text


async def test_login_issues_access_and_persists_hash_of_refresh_token(
    tokens, jwt_secret, db_sessions
):
    assert tokens["token_type"] == "Bearer"
    assert tokens["expires_in"] == 900
    claims = jwt.decode(
        tokens["access_token"],
        jwt_secret,
        algorithms=["HS256"],
        issuer="auth",
        audience="bff",
    )
    assert (claims["sub"], claims["profile_id"], claims["token_use"]) == (
        USER_ID,
        PROFILE_ID,
        "access",
    )
    assert claims["exp"] - claims["iat"] == tokens["expires_in"]
    async with db_sessions() as session:
        stored = (await session.scalars(select(Session))).one()
        assert stored.user_id == USER_ID
        assert (
            stored.refresh_token_hash
            == hashlib.sha256(tokens["refresh_token"].encode()).hexdigest()
        )
        assert stored.expires_at > datetime.now(timezone.utc)
        assert stored.is_revoked is False


@pytest.mark.parametrize("changes", [{"email": "unknown@example.com"}, {"password": "wrong"}])
async def test_login_rejects_wrong_credentials(client, registered_user, db_sessions, changes):
    response = await client.post("/auth/login", json={**CREDENTIALS, **changes})

    assert response.status_code == 401
    assert response.json()["error"]
    async with db_sessions() as session:
        assert (await session.scalars(select(Session))).all() == []


async def test_refresh_rotates_token_and_rejects_previous_one(client, tokens, jwt_secret):
    old = {"refresh_token": tokens["refresh_token"]}
    response = await client.post("/auth/refresh", json=old)

    assert response.status_code == 200, response.text
    refreshed = response.json()
    assert refreshed["refresh_token"] != old["refresh_token"]
    claims = jwt.decode(
        refreshed["access_token"],
        jwt_secret,
        algorithms=["HS256"],
        audience="bff",
    )
    assert claims["profile_id"] == PROFILE_ID
    assert (await client.post("/auth/refresh", json=old)).status_code == 401
    assert (
        await client.post(
            "/auth/refresh",
            json={"refresh_token": refreshed["refresh_token"]},
        )
    ).status_code == 200


async def test_refresh_rejects_unknown_token(client):
    response = await client.post("/auth/refresh", json={"refresh_token": "unknown-test-token"})
    assert response.status_code == 401
    assert response.json()["error"]


async def test_refresh_rejects_expired_session(client, tokens, db_sessions):
    async with db_sessions() as session:
        await session.execute(update(Session).values(expires_at=datetime.now(timezone.utc)))
        await session.commit()
    response = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 401


async def test_refresh_returns_unauthorized_if_repository_declines_rotation(
    client,
    tokens,
    monkeypatch,
):
    rotate = AsyncMock(return_value=False)
    monkeypatch.setattr(AuthRepository, "rotate_refresh_token", rotate)

    response = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 401
    rotate.assert_awaited_once()


async def test_logout_revokes_session(client, tokens):
    data = {"refresh_token": tokens["refresh_token"]}

    assert_no_content(await client.post("/auth/logout", json=data, headers=authorization(tokens)))
    assert (await client.post("/auth/refresh", json=data)).status_code == 401


async def test_logout_rejects_unknown_session(client, tokens):
    response = await client.post(
        "/auth/logout",
        json={"refresh_token": "unknown-test-token"},
        headers=authorization(tokens),
    )
    assert_unauthorized(response)


@pytest.mark.security
async def test_logout_cannot_revoke_another_users_session(
    client,
    tokens,
    db_sessions,
    password_hash,
):
    other_email = "other@example.com"
    async with db_sessions() as session:
        session.add(
            User(
                email=other_email,
                profile_id=OTHER_PROFILE_ID,
                password_hash=password_hash,
            )
        )
        await session.commit()
    other_login = await client.post("/auth/login", json={**CREDENTIALS, "email": other_email})
    assert other_login.status_code == 200
    data = {"refresh_token": tokens["refresh_token"]}

    response = await client.post(
        "/auth/logout", json=data, headers=authorization(other_login.json())
    )

    assert_unauthorized(response)
    assert (await client.post("/auth/refresh", json=data)).status_code == 200


async def test_change_password_revokes_all_sessions_and_notifies(client, tokens, producer):
    second_login = await client.post("/auth/login", json=CREDENTIALS)
    assert second_login.status_code == 200

    response = await client.post(
        "/auth/password/reset",
        json=PASSWORD_CHANGE,
        headers=authorization(tokens),
    )

    assert_no_content(response)
    for login in (tokens, second_login.json()):
        assert (
            await client.post(
                "/auth/refresh",
                json={"refresh_token": login["refresh_token"]},
            )
        ).status_code == 401
    assert (await client.post("/auth/login", json=CREDENTIALS)).status_code == 401
    assert (
        await client.post(
            "/auth/login",
            json={**CREDENTIALS, "password": PASSWORD_CHANGE["new_password"]},
        )
    ).status_code == 200
    producer.send_and_wait.assert_awaited_once()
    assert json.loads(producer.send_and_wait.await_args.kwargs["value"])["profile_id"] == PROFILE_ID


async def test_change_password_rejects_wrong_old_password(client, tokens, producer):
    response = await client.post(
        "/auth/password/reset",
        json={**PASSWORD_CHANGE, "old_password": "wrong"},
        headers=authorization(tokens),
    )

    assert response.status_code == 400
    assert response.json()["error"]
    assert (await client.post("/auth/login", json=CREDENTIALS)).status_code == 200
    producer.send_and_wait.assert_not_awaited()


async def test_change_password_rejects_valid_token_for_missing_user(client, access_headers):
    response = await client.post(
        "/auth/password/reset",
        json=PASSWORD_CHANGE,
        headers=access_headers(sub=USER_ID),
    )
    assert_unauthorized(response)


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/auth/logout", {"refresh_token": "example-test-token"}),
        ("/auth/password/reset", PASSWORD_CHANGE),
    ],
)
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
async def test_protected_auth_routes_reject_missing_or_invalid_bearer(client, path, body, headers):
    assert_unauthorized(await client.post(path, json=body, headers=headers))


@pytest.mark.parametrize(
    ("path", "body", "field"),
    [
        ("/auth/register", CREDENTIALS, "profile_id"),
        ("/auth/register", {**CREDENTIALS, "profile_id": 123}, "profile_id"),
        ("/auth/login", {"email": CREDENTIALS["email"]}, "password"),
        ("/auth/refresh", {"refresh_token": []}, "refresh_token"),
        ("/auth/logout", {}, "refresh_token"),
        ("/auth/password/reset", {"old_password": "test"}, "new_password"),
    ],
)
async def test_auth_validates_request_bodies(client, path, body, field):
    assert_validation_error(await client.post(path, json=body), "body", field)


async def request_reset_code(client, producer, email=CREDENTIALS["email"]):
    assert_no_content(await client.post("/auth/password/forgot", json={"email": email}))
    event = json.loads(producer.send_and_wait.await_args.kwargs["value"])
    code = re.search(r"\b(\d{6})\b", event["text"]).group(1)
    return code, event


async def test_password_reset_changes_password_consumes_code_and_revokes_sessions(
    client, tokens, producer, db_sessions,
):
    code, event = await request_reset_code(client, producer)
    assert (event["source"], event["email"], event["in_app"]) == (
        "security", CREDENTIALS["email"], False,
    )
    async with db_sessions() as session:
        stored = (await session.scalars(select(PasswordResetCode))).one()
        assert stored.code_hash == hashlib.sha256(code.encode()).hexdigest()
        assert stored.code_hash != code
        assert stored.expires_at == datetime.fromisoformat(event["expires_at"])

    body = {"email": CREDENTIALS["email"], "code": code, "new_password": "reset-test-password"}
    assert_no_content(await client.post("/auth/password/reset/confirm", json=body))
    async with db_sessions() as session:
        assert (await session.scalars(select(PasswordResetCode))).one().used
        sessions = (await session.scalars(select(Session))).all()
        assert sessions and all(item.is_revoked for item in sessions)
    assert (await client.post("/auth/login", json=CREDENTIALS)).status_code == 401
    assert (await client.post("/auth/login", json={
        "email": CREDENTIALS["email"], "password": body["new_password"],
    })).status_code == 200
    assert (await client.post("/auth/refresh", json={
        "refresh_token": tokens["refresh_token"],
    })).status_code == 401
    assert (await client.post("/auth/password/reset/confirm", json=body)).status_code == 400


async def test_password_reset_unknown_account_does_not_send_email(client, producer):
    assert_no_content(await client.post("/auth/password/forgot", json={
        "email": "unknown@example.com",
    }))
    producer.send_and_wait.assert_not_awaited()


@pytest.mark.parametrize("state", ["expired", "used", "attempts-exhausted"])
async def test_password_reset_rejects_unavailable_code(
    client, registered_user, producer, db_sessions, state,
):
    code, _ = await request_reset_code(client, producer)
    values = {
        "expired": {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)},
        "used": {"used": True},
        "attempts-exhausted": {"attempts": 5},
    }[state]
    async with db_sessions() as session:
        await session.execute(update(PasswordResetCode).values(**values))
        await session.commit()
    response = await client.post("/auth/password/reset/confirm", json={
        "email": CREDENTIALS["email"], "code": code, "new_password": "reset-test-password",
    })
    assert response.status_code == 400


async def test_password_reset_limits_wrong_codes(client, registered_user, producer, db_sessions):
    code, _ = await request_reset_code(client, producer)
    body = {"email": CREDENTIALS["email"], "code": "wrong-code", "new_password": "reset-test-password"}
    for _ in range(5):
        assert (await client.post("/auth/password/reset/confirm", json=body)).status_code == 400
    async with db_sessions() as session:
        assert (await session.scalars(select(PasswordResetCode))).one().attempts == 5
    body["code"] = code
    assert (await client.post("/auth/password/reset/confirm", json=body)).status_code == 400


async def test_password_reset_allows_repeated_code_after_use_and_for_another_account(
    client, registered_user, producer, db_sessions, password_hash, monkeypatch,
):
    monkeypatch.setattr("src.auth.usecase.secrets.randbelow", lambda _limit: 123456)
    code, _ = await request_reset_code(client, producer)
    assert_no_content(await client.post("/auth/password/reset/confirm", json={
        "email": CREDENTIALS["email"], "code": code, "new_password": "reset-test-password",
    }))
    assert (await request_reset_code(client, producer))[0] == code
    async with db_sessions() as session:
        session.add(User(
            id=str(uuid4()), email="other@example.com", profile_id=OTHER_PROFILE_ID,
            password_hash=password_hash,
        ))
        await session.commit()
    assert (await request_reset_code(client, producer, "other@example.com"))[0] == code
    async with db_sessions() as session:
        stored = (await session.scalars(select(PasswordResetCode))).all()
        assert len(stored) == 3
        assert len({item.code_hash for item in stored}) == 1


async def test_password_reset_reports_kafka_failure(client, registered_user, producer):
    producer.send_and_wait.side_effect = KafkaError("Test broker unavailable")
    response = await client.post("/auth/password/forgot", json={"email": CREDENTIALS["email"]})
    assert response.status_code == 503
    assert response.json()["error"]
