"""The private page of one payer, which anyone with the link can open."""

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_token, new_token
from app.models import AuditEvent, Collection, Organisation, PaymentRequest
from app.services.rate_limit import hit
from tests.factories import Factory

FIELDS = {
    *("collection_title", "organisation_name", "payer_first_name", "amount_due", "paid", "remaining"),
    *("cliq_alias", "reference", "status", "claimed_at", "is_open"),
}


class Page:
    def __init__(self, client: TestClient, request: PaymentRequest, token: str) -> None:
        self.client = client
        self.request = request
        self.path = f"/api/public/payments/{token}"

    def get(self) -> Response:
        response: Response = self.client.get(self.path)
        return response

    def claim(self) -> Response:
        response: Response = self.client.post(f"{self.path}/claim")
        return response


def new_page(client: TestClient, make: Factory, collection: Collection, **values: Any) -> Page:
    token = new_token()
    request = make.request(collection, **values)
    request.page_token_hash = hash_token(token)
    make.session.commit()
    return Page(client, request, token)


@pytest.fixture
def organisation(make: Factory) -> Organisation:
    return make.organisation()


@pytest.fixture
def collection(make: Factory, organisation: Organisation) -> Collection:
    return make.collection(organisation)


@pytest.fixture
def page(client: TestClient, make: Factory, collection: Collection) -> Page:
    return new_page(
        client, make, collection, payer_name="ليلى أحمد", phone="+962791234567", email="layla@example.com"
    )


def without_id(response: Response) -> tuple[int, dict[str, Any], dict[str, str]]:
    error = response.json()["error"]
    assert error.pop("request_id")
    headers = {name: value for name, value in response.headers.items() if name != "x-request-id"}
    return response.status_code, error, headers


def claims(db: Session) -> int:
    db.rollback()
    return db.scalar(select(func.count()).where(AuditEvent.action == "payment_request.claimed")) or 0


def test_the_page_holds_exactly_what_this_payer_needs(
    client: TestClient, make: Factory, collection: Collection, page: Page
) -> None:
    other = new_page(
        client, make, collection, payer_name="Rami Saleh", phone="+962780000001", email="rami@example.com"
    )
    response = page.get()
    assert response.status_code == 200
    assert response.json() == {
        "collection_title": "Workshop",
        "organisation_name": "Example club",
        "payer_first_name": "ليلى",
        "amount_due": "15.000",
        "paid": "0.000",
        "remaining": "15.000",
        "cliq_alias": "EXAMPLE",
        "reference": page.request.reference,
        "status": "unpaid",
        "claimed_at": None,
        "is_open": True,
    }
    assert set(other.get().json()) == FIELDS
    assert set(page.claim().json()) == FIELDS
    for answer in (page.get().text, page.claim().text):
        for secret in ("أحمد", "79123", "layla", "Rami", "Saleh", "rami", other.request.reference):
            assert secret not in answer
        for record in (page.request, other.request, collection):
            assert str(record.id) not in answer


def test_wrong_replaced_and_deleted_links_get_the_same_answer(
    client: TestClient, make: Factory, organisation: Organisation, page: Page
) -> None:
    owner = make.caller(client, make.member(organisation))
    base = f"/organisations/{organisation.id}"

    replaced = owner.post(f"{base}/payment-requests/{page.request.id}/new-link")
    assert replaced.status_code == 200
    fresh = replaced.json()["page_url"].rsplit("/", 1)[1]
    assert client.get(f"/api/public/payments/{fresh}").status_code == 200

    finished = make.collection(organisation, title="Old course", status="closed")
    deleted = new_page(client, make, finished)
    assert deleted.get().status_code == 200
    gone = owner.post(f"{base}/collections/{finished.id}/delete-personal-data", json={"title": "Old course"})
    assert gone.status_code == 204

    prefix = "/api/public/payments"
    paths = [
        page.path,
        deleted.path,
        f"{prefix}/{new_token()}",
        f"{prefix}/x",
        f"{prefix}/{'x' * 3000}",
        f"{prefix}/%00",
        f"{prefix}/{hash_token(fresh)}",
        f"{prefix}/{page.request.id}",
        f"{prefix}/deleted:{deleted.request.id}",
    ]
    answers = [without_id(client.get(path)) for path in paths]
    answers += [without_id(client.post(f"{path}/claim")) for path in paths]
    assert answers[0][0] == 404
    assert all(answer == answers[0] for answer in answers)


def test_a_claim_is_remembered_and_never_changes_the_status(page: Page, db: Session) -> None:
    before = page.get().json()
    after = page.claim().json()
    assert after.pop("claimed_at")
    assert before.pop("claimed_at") is None
    assert after == before
    assert after["status"] == "unpaid"
    first = page.get().json()["claimed_at"]
    assert page.claim().json()["claimed_at"] == first
    assert claims(db) == 1


def test_two_claims_at_the_same_moment_are_one(page: Page, db: Session) -> None:
    together = threading.Barrier(8, timeout=10)
    answers: list[Response] = []

    def claim() -> None:
        together.wait()
        answers.append(page.claim())

    threads = [threading.Thread(target=claim, daemon=True) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
        assert not thread.is_alive()
    assert [answer.status_code for answer in answers] == [200] * 8
    assert len({answer.json()["claimed_at"] for answer in answers}) == 1
    assert claims(db) == 1


def test_a_cancelled_payment_cannot_be_claimed(
    client: TestClient, make: Factory, collection: Collection, db: Session
) -> None:
    cancelled = new_page(client, make, collection, cancelled_at=datetime.now(UTC))
    answer = cancelled.claim()
    assert answer.status_code == 200
    assert (answer.json()["status"], answer.json()["claimed_at"]) == ("cancelled", None)
    assert claims(db) == 0


def test_the_money_on_the_page_comes_from_the_bank_only(
    client: TestClient, make: Factory, organisation: Organisation, page: Page
) -> None:
    owner = make.caller(client, make.member(organisation))
    transaction = make.transaction(make.statement(organisation), "20.000")
    page.claim()

    def pay(amount: str) -> None:
        other = {"request_id": str(page.request.id), "amount": amount}
        response = owner.post(
            f"/organisations/{organisation.id}/review/{transaction.id}/confirm", json={"allocations": [other]}
        )
        assert response.status_code == 200, response.text

    pay("20.000")
    shown = page.get().json()
    assert (shown["status"], shown["paid"], shown["remaining"]) == ("overpaid", "20.000", "0.000")
    refund = {"id": str(uuid.uuid4()), "amount": "20.000", "note": "private note"}
    response = owner.post(
        f"/organisations/{organisation.id}/payment-requests/{page.request.id}/refunds", json=refund
    )
    assert response.status_code == 201
    shown = page.get().json()
    assert (shown["status"], shown["paid"], shown["remaining"]) == ("refunded", "0.000", "15.000")
    assert "private note" not in page.get().text


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, True),
        ({"status": "draft"}, False),
        ({"status": "closed"}, False),
        ({"opens_at": None, "closes_at": None}, True),
        ({"opens_at": datetime.now(UTC) + timedelta(hours=1)}, False),
        ({"closes_at": datetime.now(UTC) - timedelta(minutes=1)}, False),
    ],
)
def test_the_page_says_whether_the_collection_is_open(
    values: dict[str, Any], expected: bool, client: TestClient, make: Factory, organisation: Organisation
) -> None:
    page = new_page(client, make, make.collection(organisation, **values))
    assert page.get().json()["is_open"] is expected


@pytest.mark.usefixtures("frozen_limits")
def test_every_answer_stays_out_of_search_engines_caches_and_referrers(page: Page, db: Session) -> None:
    wrong = page.client.get(f"/api/public/payments/{uuid.uuid4()}")
    answers = [page.get(), page.claim(), wrong]
    for _ in range(300):
        hit(db, "public-view:testclient", 1000, timedelta(minutes=1))
    limited = page.get()
    assert limited.status_code == 429
    for answer in (*answers, limited):
        assert answer.headers["x-robots-tag"] == "noindex"
        assert answer.headers["referrer-policy"] == "no-referrer"
        assert answer.headers["cache-control"] == "no-store"
        assert "set-cookie" not in answer.headers


def test_an_error_on_our_side_is_not_indexed_either(
    page: Page, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("database away")

    monkeypatch.setattr("app.services.public_payments._read", fail)
    answer = page.get()
    assert answer.status_code == 500
    assert "database away" not in answer.text
    assert answer.headers["x-robots-tag"] == "noindex"
    assert answer.headers["referrer-policy"] == "no-referrer"
    assert answer.headers["cache-control"] == "no-store"
    error = answer.json()["error"]
    assert (error["code"], error["request_id"]) == ("internal_error", answer.headers["x-request-id"])
    assert [record.name for record in caplog.records if record.levelname == "ERROR"] == [
        "app.api.public_payments"
    ]
