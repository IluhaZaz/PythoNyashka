import json
from datetime import datetime, timedelta
from unittest.mock import create_autospec
from uuid import UUID

import pytest
from aiokafka import AIOKafkaProducer

from src.infrastructure.messaging.kafka.publisher import NotificationPublisher
from src.match import dependencies
from src.match.infrastructure.storage.postgresql.models import Match
from src.match.main import app
from src.profile.infrastructure.storage.postgresql.models import Profile
from tests.helpers import (
    MATCH_ID,
    MISSING_ID,
    TIMESTAMP,
    assert_no_content,
    assert_validation_error,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def producer():
    return create_autospec(AIOKafkaProducer, instance=True)


@pytest.fixture
async def client(service_client, monkeypatch, producer):
    publisher = NotificationPublisher(producer, source="match")
    monkeypatch.setattr(app.state, "notification_publisher", publisher, raising=False)
    async with service_client(app, dependencies) as http:
        yield http


@pytest.fixture
async def pair(seed_profile):
    return await seed_profile(), await seed_profile()


@pytest.fixture
async def pending_match(db_sessions, pair):
    actor, target = pair
    async with db_sessions() as session:
        session.add(Match(id=MATCH_ID, initiator_profile_id=actor, target_profile_id=target))
        await session.commit()
    return actor, target


async def test_get_match_prioritizes_incoming_like_and_keeps_card_until_swipe(
    client,
    pair,
    seed_profile,
    db_sessions,
):
    actor, candidate = pair
    # Without incoming-like priority, the candidate with the lower ID would be first.
    other, liked_by = sorted((candidate, await seed_profile()))
    async with db_sessions() as session:
        session.add(
            Match(
                initiator_profile_id=liked_by,
                target_profile_id=actor,
                decision="accepted",
            )
        )
        await session.commit()

    params = {"profile_id": actor}
    first = await client.get("/matches", params=params)
    assert first.status_code == 200, first.text
    match = first.json()
    UUID(match["id"])
    assert match["initiatorProfileId"] == actor
    assert match["targetProfileId"] == liked_by
    assert match["status"] == "noResponse"
    assert match["createdAt"]

    repeated = await client.get("/matches", params=params)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json() == match
    assert_no_content(await client.post(f"/matches/{match['id']}/dislike", params=params))

    second = await client.get("/matches", params=params)
    assert second.status_code == 200
    second_match = second.json()
    assert second_match["targetProfileId"] == other
    assert_no_content(await client.post(f"/matches/{second_match['id']}/dislike", params=params))

    exhausted = await client.get("/matches", params=params)
    assert exhausted.status_code == 404
    assert exhausted.json() == {"error": "No matches available"}


@pytest.mark.parametrize(
    "filters",
    [
        {"gender": "male"},
        {"age_min": 29},
        {"age_max": 27},
        {"tags": ["python", "rust"]},
    ],
)
async def test_filters_can_hide_a_pending_card_without_swiping(client, pending_match, filters):
    actor, _ = pending_match  # 28, female, python + sql
    params = {"profile_id": actor}
    hidden = await client.get("/matches", params={**params, **filters})
    assert hidden.status_code == 404, hidden.text

    history = await client.get("/matches/history", params=params)
    assert history.json() == {"matches": []}
    restored = await client.get("/matches", params=params)
    assert restored.json()["id"] == MATCH_ID


async def test_switching_filters_reuses_only_matching_pending_cards(
    client, pending_match, seed_profile, db_sessions,
):
    actor, first = pending_match
    second = await seed_profile()
    async with db_sessions() as session:
        candidate = await session.get(Profile, second)
        candidate.gender = "male"
        candidate.age = 32
        candidate.tags = ["python", "rust", "sql"]
        await session.commit()

    params = {"profile_id": actor}
    filters = {**params, "gender": "male", "age_min": 32, "age_max": 32, "tags": ["python", "rust"]}
    switched = await client.get("/matches", params=filters)
    assert switched.status_code == 200, switched.text
    assert switched.json()["targetProfileId"] == second
    repeated = await client.get("/matches", params=filters)
    assert repeated.json() == switched.json()

    restored = await client.get("/matches", params={**params, "gender": "female"})
    assert restored.json()["targetProfileId"] == first
    assert restored.json()["id"] == MATCH_ID
    assert_no_content(await client.post(f"/matches/{MATCH_ID}/dislike", params=params))
    assert (await client.get("/matches", params={**params, "gender": "female"})).status_code == 404
    assert (await client.get("/matches", params=params)).json() == switched.json()


async def test_get_match_rejects_unknown_profile(client):
    response = await client.get("/matches", params={"profile_id": MISSING_ID})
    assert response.status_code == 404
    assert response.json()["error"]


@pytest.mark.parametrize(
    ("swipe", "stored_decision", "status"),
    [
        ("like", "accepted", "noResponse"),
        ("dislike", "rejected", "rejected"),
    ],
)
async def test_swipe_persists_decision_and_exposes_it_in_history(
    client,
    pending_match,
    db_sessions,
    swipe,
    stored_decision,
    status,
):
    actor, target = pending_match
    params = {"profile_id": actor}
    response = await client.post(f"/matches/{MATCH_ID}/{swipe}", params=params)

    assert_no_content(response)
    async with db_sessions() as session:
        assert (await session.get(Match, MATCH_ID)).decision == stored_decision
    history = await client.get("/matches/history", params=params)
    assert history.status_code == 200, history.text
    (item,) = history.json()["matches"]
    assert item["id"] == MATCH_ID
    assert item["targetProfileId"] == target
    assert (item["mySwipe"], item["status"]) == (swipe, status)


@pytest.mark.parametrize("swipe", ["like", "dislike"])
@pytest.mark.security
async def test_swipe_returns_not_found_for_unknown_or_unowned_match(client, pending_match, swipe):
    actor, target = pending_match
    for match_id, profile_id in [(MISSING_ID, actor), (MATCH_ID, target)]:
        response = await client.post(
            f"/matches/{match_id}/{swipe}",
            params={"profile_id": profile_id},
        )
        assert response.status_code == 404
        assert response.json() == {"error": "Match not found"}

    response = await client.get("/matches/history", params={"profile_id": actor})
    assert response.status_code == 200
    assert response.json() == {"matches": []}
    current = await client.get("/matches", params={"profile_id": actor})
    assert current.status_code == 200, current.text
    assert current.json()["id"] == MATCH_ID


@pytest.mark.parametrize(
    ("own", "reciprocal", "my_swipe", "status"),
    [
        ("accepted", "accepted", "like", "accepted"),
        ("accepted", "rejected", "like", "rejected"),
        ("accepted", "noResponse", "like", "noResponse"),
        ("rejected", "accepted", "dislike", "rejected"),
    ],
)
async def test_history_computes_status_from_legacy_stored_swipes(
    client,
    pair,
    db_sessions,
    own,
    reciprocal,
    my_swipe,
    status,
):
    actor, target = pair
    async with db_sessions() as session:
        session.add_all(
            [
                Match(
                    id=MATCH_ID, initiator_profile_id=actor, target_profile_id=target, decision=own
                ),
                Match(initiator_profile_id=target, target_profile_id=actor, decision=reciprocal),
            ]
        )
        await session.commit()

    response = await client.get("/matches/history", params={"profile_id": actor})

    assert response.status_code == 200, response.text
    (item,) = response.json()["matches"]
    assert (item["id"], item["mySwipe"], item["status"]) == (MATCH_ID, my_swipe, status)


@pytest.mark.parametrize(("swipe", "status"), [("like", "accepted"), ("dislike", "rejected")])
async def test_history_shows_incoming_like_until_recipient_answers(
    client, pending_match, swipe, status,
):
    sender, recipient = pending_match
    sender_params = {"profile_id": sender}
    recipient_params = {"profile_id": recipient}
    assert_no_content(await client.post(f"/matches/{MATCH_ID}/like", params=sender_params))

    response = await client.get("/matches/history", params=recipient_params)
    assert response.status_code == 200, response.text
    (incoming,) = response.json()["matches"]
    assert incoming["id"] == MATCH_ID
    assert (incoming["initiatorProfileId"], incoming["targetProfileId"]) == (sender, recipient)
    assert (incoming["mySwipe"], incoming["status"]) == (None, "noResponse")

    for _ in range(2):
        assert_no_content(
            await client.post(f"/matches/{MATCH_ID}/{swipe}", params=recipient_params)
        )

    response = await client.get("/matches/history", params=recipient_params)
    assert response.status_code == 200, response.text
    (answered,) = response.json()["matches"]
    assert answered["id"] != MATCH_ID
    assert (answered["initiatorProfileId"], answered["targetProfileId"]) == (recipient, sender)
    assert (answered["mySwipe"], answered["status"]) == (swipe, status)

    response = await client.get("/matches/history", params=sender_params)
    assert response.status_code == 200, response.text
    (original,) = response.json()["matches"]
    assert original["id"] == MATCH_ID
    assert (original["mySwipe"], original["status"]) == ("like", status)


@pytest.mark.parametrize("reply_from", ["incoming", "incoming_with_pending_card", "feed"])
async def test_reciprocal_like_notifies_both_profiles_once(
    client, pending_match, producer, reply_from,
):
    sender, recipient = pending_match
    assert_no_content(await client.post(f"/matches/{MATCH_ID}/like", params={"profile_id": sender}))
    producer.send_and_wait.assert_awaited_once()
    first = json.loads(producer.send_and_wait.await_args.kwargs["value"])
    assert first["profile_id"] == recipient and first["in_app"] and first["email"] is None
    producer.send_and_wait.reset_mock()

    params = {"profile_id": recipient}
    reply_id = MATCH_ID
    if reply_from != "incoming":
        card = await client.get("/matches", params=params)
        assert card.status_code == 200
        if reply_from == "feed":
            reply_id = card.json()["id"]

    assert_no_content(await client.post(f"/matches/{reply_id}/like", params=params))
    calls = producer.send_and_wait.await_args_list
    assert len(calls) == 2
    events = [json.loads(call.kwargs["value"]) for call in calls]
    assert {event["profile_id"] for event in events} == {sender, recipient}
    for event in events:
        assert event["in_app"] is True
        assert event["email"] == f"{event['profile_id']}@example.com"
        assert event["subject"] == "У вас мэтч в PythoNyashka"

    producer.send_and_wait.reset_mock()
    assert_no_content(await client.post(f"/matches/{reply_id}/like", params=params))
    producer.send_and_wait.assert_not_awaited()


async def test_rejecting_incoming_like_does_not_notify(client, pending_match, producer):
    sender, recipient = pending_match
    assert_no_content(await client.post(f"/matches/{MATCH_ID}/like", params={"profile_id": sender}))
    producer.send_and_wait.reset_mock()

    assert_no_content(await client.post(
        f"/matches/{MATCH_ID}/dislike", params={"profile_id": recipient},
    ))
    producer.send_and_wait.assert_not_awaited()


async def test_history_orders_by_creation_and_paginates(client, pair, seed_profile, db_sessions):
    actor, first_target = pair
    second_target = await seed_profile()
    timestamp = datetime.fromisoformat(TIMESTAMP)
    async with db_sessions() as session:
        session.add_all(
            [
                Match(
                    initiator_profile_id=actor,
                    target_profile_id=first_target,
                    decision="accepted",
                    created_at=timestamp,
                ),
                Match(
                    initiator_profile_id=actor,
                    target_profile_id=second_target,
                    decision="rejected",
                    created_at=timestamp + timedelta(seconds=1),
                ),
            ]
        )
        await session.commit()

    for page, expected in [
        ({"limit": 100}, [second_target, first_target]),
        ({"limit": 1}, [second_target]),
        ({"limit": 1, "offset": 1}, [first_target]),
        ({"offset": 2}, []),
    ]:
        response = await client.get("/matches/history", params={"profile_id": actor, **page})
        assert response.status_code == 200
        assert [item["targetProfileId"] for item in response.json()["matches"]] == expected


@pytest.mark.parametrize(("key", "value"), [("offset", -1), ("limit", 0), ("limit", 101)])
async def test_history_validates_pagination(client, key, value):
    response = await client.get("/matches/history", params={"profile_id": MISSING_ID, key: value})
    assert_validation_error(response, "query", key)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/matches"),
        ("GET", "/matches/history"),
        ("POST", f"/matches/{MATCH_ID}/like"),
        ("POST", f"/matches/{MATCH_ID}/dislike"),
    ],
)
async def test_match_routes_require_profile_id(client, method, path):
    assert_validation_error(await client.request(method, path), "query", "profile_id")
