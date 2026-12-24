"""API keys and the public API for other systems."""

import json
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.models import ApiKey, Base, Collection, IdempotencyKey, PaymentRequest
from app.services import api_keys, rate_limit
from tests.factories import Factory

WRITE, READ = "payment_requests:write", "payment_requests:read"
BODY = {"payer_name": "Lina Testwell", "amount_due": "15.000", "email": "lina@example.com"}


class Integration:
    """An organisation with an open collection and a key for both scopes."""

    def __init__(self, make: Factory, client: TestClient) -> None:
        self.client = client
        self.organisation = make.organisation()
        self.owner = make.caller(client, make.member(self.organisation))
        self.collection = make.collection(self.organisation)
        self.keys = f"/organisations/{self.organisation.id}/api-keys"
        self.id, self.secret = self.new_key(WRITE, READ)

    def new_key(self, *scopes: str) -> tuple[str, str]:
        answer = self.owner.post(self.keys, json={"name": "Shop", "scopes": scopes})
        assert answer.status_code == 201, answer.text
        return answer.json()["api_key"]["id"], answer.json()["secret"]

    def call(self, method: str, path: str, secret: str | None = None, **options: Any) -> Response:
        headers = {"Authorization": f"Bearer {secret or self.secret}", **options.pop("headers", {})}
        answer: Response = self.client.request(method, f"/api/v1{path}", headers=headers, **options)
        return answer

    def create(
        self,
        key: str = "order-1",
        secret: str | None = None,
        collection: Collection | None = None,
        **changes: Any,
    ) -> Response:
        return self.call(
            "POST",
            f"/collections/{(collection or self.collection).id}/payment-requests",
            secret,
            headers={"Idempotency-Key": key, "Content-Type": "application/json"},
            # Written by json.dumps, because it escapes characters that httpx refuses to encode.
            content=json.dumps({**BODY, **changes}),
        )


@pytest.fixture
def shop(make: Factory, client: TestClient) -> Integration:
    return Integration(make, client)


class Clock(datetime):
    """Stands still, so that no minute ends in the middle of a test."""

    moment = datetime(2027, 1, 1, 12, 0, 30, tzinfo=UTC)

    @classmethod
    def now(cls, tz: Any = None) -> "Clock":
        return cls.fromtimestamp(cls.moment.timestamp(), tz)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> type[Clock]:
    monkeypatch.setattr(rate_limit, "datetime", Clock)
    monkeypatch.setattr(Clock, "moment", Clock.moment)
    return Clock


def code(answer: Response) -> str:
    error: str = answer.json()["error"]["code"]
    return error


def count(db: Session, model: type[Base]) -> int:
    db.rollback()
    return db.scalar(select(func.count()).select_from(model)) or 0


def at_once(number: int, call: Callable[[int], None]) -> None:
    barrier = threading.Barrier(number)

    def run(index: int) -> None:
        barrier.wait(10)
        call(index)

    threads = [threading.Thread(target=run, args=(index,), daemon=True) for index in range(number)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert not any(thread.is_alive() for thread in threads)


# Keys


def test_a_new_payment_request_can_be_read_back(shop: Integration) -> None:
    created = shop.create()
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "no-store"
    body = created.json()
    assert (body["amount_due"], body["paid"], body["remaining"]) == ("15.000", "0.000", "15.000")
    assert (body["status"], body["collection_id"]) == ("unpaid", str(shop.collection.id))
    token = body.pop("page_url").rpartition("/")[2]
    assert shop.client.get(f"/api/public/payments/{token}").status_code == 200
    assert shop.call("GET", f"/payment-requests/{body['id']}").json() == body
    assert "Lina" not in created.text
    listed = shop.owner.get(shop.keys).json()["items"]
    assert listed[0]["last_used_at"] is not None
    log = f"/organisations/{shop.organisation.id}/audit-events/verify"
    assert shop.owner.get(log).json()["intact"] is True


def test_the_key_is_shown_once_and_only_its_hash_is_stored(shop: Integration, db: Session) -> None:
    random_part = shop.secret.split("_", 2)[2]
    assert len(random_part) >= 40
    assert random_part not in shop.owner.get(shop.keys).text
    assert random_part not in shop.owner.get(f"/organisations/{shop.organisation.id}/audit-events").text
    assert random_part not in everything_stored(db)


def everything_stored(db: Session) -> str:
    db.rollback()
    return "\n".join(
        row
        for table in Base.metadata.sorted_tables
        for row in db.scalars(text(f'SELECT row_to_json(t)::text FROM "{table.name}" t'))
    )


def test_each_scope_allows_only_its_own_call(shop: Integration, db: Session) -> None:
    _, writer = shop.new_key(WRITE)
    _, reader = shop.new_key(READ)
    created = shop.create(secret=writer)
    assert created.status_code == 201
    path = f"/payment-requests/{created.json()['id']}"
    assert shop.call("GET", path, reader).status_code == 200
    assert (shop.call("GET", path, writer).status_code, code(shop.call("GET", path, writer))) == (
        403,
        "scope_missing",
    )
    refused = shop.create("order-2", secret=reader)
    assert (refused.status_code, code(refused)) == (403, "scope_missing")
    assert count(db, PaymentRequest) == 1


@pytest.mark.parametrize("scopes", [[], ["admin"], [WRITE, "payment_requests:delete"]])
def test_unknown_or_missing_scopes_are_refused(scopes: list[str], shop: Integration) -> None:
    assert shop.owner.post(shop.keys, json={"name": "Shop", "scopes": scopes}).status_code == 422


def test_a_revoked_key_stops_at_once_and_only_that_key(shop: Integration) -> None:
    _, other = shop.new_key(WRITE)
    assert shop.create().status_code == 201
    for _ in range(2):
        assert shop.owner.post(f"{shop.keys}/{shop.id}/revoke").status_code == 204
    refused = shop.create()
    assert (refused.status_code, code(refused)) == (401, "invalid_api_key")
    assert shop.create("order-2", secret=other).status_code == 201
    log = shop.owner.get(f"/organisations/{shop.organisation.id}/audit-events").text
    assert log.count("api_key.revoked") == 1


def test_a_wrong_key_always_gets_the_same_answer(shop: Integration) -> None:
    prefix = shop.secret.split("_", 2)[1]
    bad = ["tq_", "tq", "x", f"tq_{prefix}_", f"tq_{prefix}_wrong", f"tq_{'0' * 12}_wrong", shop.secret + "x"]
    answers = [shop.call("GET", f"/payment-requests/{uuid.uuid4()}", secret) for secret in bad]
    answers.append(shop.client.get(f"/api/v1/payment-requests/{uuid.uuid4()}"))
    answers.append(shop.owner.get(f"/v1/payment-requests/{uuid.uuid4()}"))  # cookies are no key
    for answer in answers:
        error = {**answer.json()["error"], "request_id": None}
        assert (answer.status_code, error) == (
            401,
            {
                "code": "invalid_api_key",
                "message": "The API key is missing or not valid.",
                "details": None,
                "request_id": None,
            },
        )


def test_a_key_opens_nothing_but_the_public_api(shop: Integration) -> None:
    headers = {"Authorization": f"Bearer {shop.secret}"}
    for path in ("", "/collections", "/members", "/api-keys", "/review", "/audit-events"):
        answer = shop.client.get(f"/api/organisations/{shop.organisation.id}{path}", headers=headers)
        assert answer.status_code == 401, path


def test_another_organisations_records_do_not_exist(
    shop: Integration, make: Factory, client: TestClient, db: Session
) -> None:
    other = Integration(make, client)
    theirs = other.create().json()["id"]
    answers = [
        shop.create(collection=other.collection),
        shop.call("GET", f"/payment-requests/{theirs}"),
        shop.call("GET", f"/payment-requests/{uuid.uuid4()}"),
    ]
    assert [(answer.status_code, code(answer)) for answer in answers] == [(404, "not_found")] * 3
    assert count(db, PaymentRequest) == 1
    assert shop.owner.post(f"{shop.keys}/{other.id}/revoke").status_code == 404
    assert other.create("order-2").status_code == 201


def test_a_price_option_of_another_collection_is_refused(shop: Integration, make: Factory) -> None:
    answer = shop.create(price_option_id=str(uuid.uuid4()))
    assert (answer.status_code, code(answer)) == (422, "price_option_unknown")


def test_only_owners_manage_keys(shop: Integration, make: Factory, client: TestClient, db: Session) -> None:
    for user, status in (
        (make.member(shop.organisation, "treasurer"), 403),
        (make.member(shop.organisation, "viewer"), 403),
        (make.member(make.organisation()), 404),
    ):
        caller = make.caller(client, user)
        assert caller.get(shop.keys).status_code == status
        assert caller.post(shop.keys, json={"name": "x", "scopes": [READ]}).status_code == status
        assert caller.post(f"{shop.keys}/{shop.id}/revoke").status_code == status
    assert count(db, ApiKey) == 1
    assert shop.create().status_code == 201


def test_simultaneous_requests_cannot_pass_the_limit_of_twenty(shop: Integration, db: Session) -> None:
    for _ in range(14):
        shop.new_key(READ)
    results: list[str] = []

    def create(_: int) -> None:
        with get_sessionmaker()() as session:
            try:
                api_keys.create(
                    session,
                    organisation_id=shop.organisation.id,
                    actor_id=shop.owner.user_id,
                    name="Shop",
                    scopes=["payment_requests:read"],
                )
                results.append("created")
            except AppError as error:
                results.append(error.code)

    at_once(12, create)
    assert sorted(results) == ["api_key_limit"] * 7 + ["created"] * 5
    assert count(db, ApiKey) == 20
    assert shop.owner.post(f"{shop.keys}/{shop.id}/revoke").status_code == 204
    shop.new_key(READ)


# Rate limits


def test_a_key_can_make_120_calls_a_minute(shop: Integration, clock: type[Clock]) -> None:
    _, other = shop.new_key(READ)
    path = f"/payment-requests/{uuid.uuid4()}"
    assert {shop.call("GET", path).status_code for _ in range(120)} == {404}
    limited = shop.call("GET", path)
    assert (limited.status_code, code(limited)) == (429, "rate_limited")
    assert 30 <= int(limited.headers["retry-after"]) <= 31
    assert shop.call("GET", path, other).status_code == 404, "each key has its own limit"
    clock.moment += timedelta(seconds=int(limited.headers["retry-after"]))
    assert shop.call("GET", path).status_code == 404


def test_guessing_keys_is_limited_without_locking_out_good_ones(
    shop: Integration, clock: type[Clock]
) -> None:
    path = f"/payment-requests/{uuid.uuid4()}"
    statuses = [shop.call("GET", path, f"tq_{number:012}_x").status_code for number in range(21)]
    assert statuses == [401] * 20 + [429]
    assert shop.call("GET", path).status_code == 404


# Idempotency


def test_a_repeated_call_gets_the_first_answer_without_the_link(shop: Integration, db: Session) -> None:
    first = shop.create().json()
    assert first["page_url"].startswith("http")
    # The same request in another spelling.
    for repeat in (shop.create(), shop.create(amount_due="15"), shop.create(payer_name="  Lina  Testwell ")):
        assert repeat.status_code == 201, repeat.text
        assert repeat.json() == {**first, "page_url": None}
    assert count(db, PaymentRequest) == 1


def test_the_first_answer_stays_the_same_after_the_payment_changed(shop: Integration) -> None:
    first = shop.create().json()
    base = f"/organisations/{shop.organisation.id}"
    assert shop.owner.post(f"{base}/payment-requests/{first['id']}/cancel").status_code == 200
    assert shop.owner.post(f"{base}/collections/{shop.collection.id}/close").status_code == 200
    assert shop.create().json() == {**first, "page_url": None}
    assert shop.create("order-2").status_code == 409


@pytest.mark.parametrize(
    "change",
    [{"amount_due": "15.001"}, {"payer_name": "Other"}, {"email": None}, {"phone": "0790000000"}],
)
def test_a_used_key_with_another_body_is_refused(
    change: dict[str, Any], shop: Integration, db: Session
) -> None:
    shop.create()
    refused = shop.create(**change)
    assert (refused.status_code, code(refused)) == (422, "idempotency_key_reused")
    assert count(db, PaymentRequest) == 1


def test_a_used_key_with_another_collection_is_refused(shop: Integration, make: Factory, db: Session) -> None:
    shop.create()
    assert code(shop.create(collection=make.collection(shop.organisation))) == "idempotency_key_reused"
    assert count(db, PaymentRequest) == 1


def test_a_failed_call_does_not_use_up_its_key(shop: Integration, db: Session) -> None:
    assert shop.create(amount_due=None).status_code == 422
    assert shop.create(price_option_id=str(uuid.uuid4())).status_code == 422
    assert count(db, IdempotencyKey) == 0
    assert shop.create().status_code == 201


def test_two_organisations_and_two_keys_can_use_the_same_idempotency_key(
    shop: Integration, make: Factory, client: TestClient, db: Session
) -> None:
    other = Integration(make, client)
    _, second = shop.new_key(WRITE)
    answers = [shop.create(), shop.create(secret=second), other.create()]
    assert [answer.status_code for answer in answers] == [201] * 3
    assert len({answer.json()["id"] for answer in answers}) == 3
    assert all(answer.json()["page_url"] for answer in answers)


def test_simultaneous_repeats_create_one_request(shop: Integration, db: Session) -> None:
    answers: list[Response] = []
    at_once(8, lambda _: answers.append(shop.create()))
    assert [answer.status_code for answer in answers] == [201] * 8
    assert len({answer.json()["id"] for answer in answers}) == 1
    assert sum(answer.json()["page_url"] is not None for answer in answers) == 1
    assert count(db, PaymentRequest) == 1


def test_simultaneous_calls_with_one_key_and_different_bodies_create_one_request(
    shop: Integration, db: Session
) -> None:
    statuses: list[int] = []
    at_once(8, lambda n: statuses.append(shop.create(amount_due=f"{n + 1}.000").status_code))
    assert sorted(statuses) == [201] + [422] * 7
    assert count(db, PaymentRequest) == 1


def test_the_idempotency_key_is_required_and_limited(shop: Integration) -> None:
    path = f"/collections/{shop.collection.id}/payment-requests"
    assert shop.call("POST", path, json=BODY).status_code == 422
    assert shop.create("").status_code == 422
    assert shop.create("k" * 256).status_code == 422
    assert shop.create("k" * 255).status_code == 201


@pytest.mark.parametrize(
    "change",
    [
        {"amount_due": 15},
        {"amount_due": 15.0},
        {"amount_due": "15.0001"},
        {"amount_due": "0"},
        {"amount_due": "-1.000"},
        {"amount_due": "NaN"},
        {"amount_due": "1000000000.000"},
        {"payer_name": ""},
        {"payer_name": "a\x00b"},
        {"payer_name": "a\ud800b"},
        {"email": "nobody"},
    ],
    ids=ascii,
)
def test_bad_values_are_refused_and_not_repeated_in_the_answer(
    change: dict[str, Any], shop: Integration, db: Session
) -> None:
    refused = shop.create(**change)
    assert (refused.status_code, code(refused)) == (422, "invalid_input")
    assert "Lina" not in refused.text
    assert count(db, PaymentRequest) == 0


def test_after_personal_data_is_deleted_no_name_is_stored_anywhere(shop: Integration, db: Session) -> None:
    first = shop.create(phone="0790000000").json()
    path = f"/organisations/{shop.organisation.id}/collections/{shop.collection.id}"
    assert "Lina" in everything_stored(db)
    assert shop.owner.post(f"{path}/close").status_code == 200
    deleted = shop.owner.post(f"{path}/delete-personal-data", json={"title": shop.collection.title})
    assert deleted.status_code == 204, deleted.text
    stored = everything_stored(db).lower()
    for private in ("lina", "testwell", "790000000"):
        assert private not in stored
    assert shop.create(phone="0790000000").json() == {**first, "page_url": None}
