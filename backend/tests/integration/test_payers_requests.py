"""Payers of a collection through the real routes."""

import json
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.core.security import hash_token
from app.matching.reference import is_valid, new_code
from app.models import Allocation, AuditEvent, Collection, Job, Organisation, PaymentRequest, RefundRecord
from app.services import audit
from app.services import payment_requests as service
from app.services.rate_limit import hit
from tests.factories import Caller, Factory

STATUSES = ("unpaid", "partial", "paid", "overpaid", "refunded", "cancelled")


class Payers:
    """One member's view of one open collection."""

    def __init__(self, caller: Caller, owner: Organisation, collection: Collection) -> None:
        self.caller = caller
        self.owner = owner
        self.collection = collection
        self.organisation = f"/organisations/{collection.organisation_id}"
        self.base = f"{self.organisation}/collections/{collection.id}/payment-requests"

    def add(self, **body: Any) -> Response:
        return self.caller.post(self.base, json={"payer_name": "Sami Ali", "amount_due": "15.000", **body})

    def load(self, content: str | bytes) -> Response:
        return self.caller.post(f"{self.base}/import", files={"file": ("payers.csv", content)})

    def edit(self, request_id: object, **body: Any) -> Response:
        return self.caller.request("PATCH", f"{self.organisation}/payment-requests/{request_id}", json=body)

    def act(self, request_id: object, action: str) -> Response:
        return self.caller.post(f"{self.organisation}/payment-requests/{request_id}/{action}")

    def page(self, **params: Any) -> dict[str, Any]:
        response = self.caller.get(self.base, params=params)
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()
        return found

    def all(self, **params: Any) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        cursor = None
        for _ in range(200):
            page = self.page(**params, **({"cursor": cursor} if cursor else {}))
            items += page["items"]
            cursor = page["next_cursor"]
            if cursor is None:
                return items
        raise AssertionError("the pages never end")


@pytest.fixture
def payers(client: TestClient, make: Factory) -> Payers:
    organisation = make.organisation()
    return Payers(
        make.caller(client, make.member(organisation, "treasurer")),
        organisation,
        make.collection(organisation),
    )


def code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def in_thread(run: Callable[[], Response]) -> tuple[threading.Thread, list[Response]]:
    results: list[Response] = []
    thread = threading.Thread(target=lambda: results.append(run()), daemon=True)
    thread.start()
    return thread, results


def finish(*threads: threading.Thread) -> None:
    for thread in threads:
        thread.join(15)
        assert not thread.is_alive(), "still waiting"


def request_count(db: Session) -> int:
    db.rollback()
    return db.scalar(select(func.count()).select_from(PaymentRequest)) or 0


# Import


@pytest.mark.parametrize(("count", "limit"), [(1000, 10), (5000, 30)])
def test_many_payers_are_imported_cleanly(count: int, limit: int, payers: Payers, db: Session) -> None:
    lines = [f"دافع {n},07{90000000 + n},payer{n}@example.com,{n % 50 + 1}.250" for n in range(count)]
    started = time.perf_counter()
    response = payers.load("\n".join(["name,phone,email,amount", *lines]))
    seconds = time.perf_counter() - started
    assert response.status_code == 201, response.text[:500]
    assert seconds < limit, f"{seconds:.1f} s"

    items = response.json()["items"]
    assert len(items) == count
    assert len({item["reference"] for item in items}) == count
    assert all(is_valid(item["reference"]) for item in items)
    assert len({item["page_url"] for item in items}) == count

    saved = {row.id: row for row in db.scalars(select(PaymentRequest))}
    assert len(saved) == count
    for n, item in enumerate(items):
        row = saved[uuid.UUID(item["id"])]
        assert (row.payer_name, row.phone, row.email, row.amount_due, row.reference, row.page_token_hash) == (
            f"دافع {n}",
            f"+9627{90000000 + n}",
            f"payer{n}@example.com",
            Decimal(f"{n % 50 + 1}.250"),
            item["reference"],
            hash_token(item["page_url"].rsplit("/", 1)[1]),
        )
    events = db.scalars(select(AuditEvent)).all()
    total = f"{sum(Decimal(item['amount_due']) for item in items):.3f}"
    assert [(event.action, event.after) for event in events] == [
        ("payment_request.imported", {"count": count, "total_due": total})
    ]


def test_one_bad_line_adds_nobody(payers: Payers, db: Session) -> None:
    lines = ["name,amount", *(f"Payer {n},5" for n in range(50)), 'Bad,"12,500"', "Last,5"]
    response = payers.load("\n".join(lines))
    assert code(response) == (422, "payer_file_bad_lines")
    assert response.json()["error"]["details"] == [{"line": 52, "reasons": ["amount_invalid"]}]
    assert request_count(db) == 0
    assert db.scalar(select(func.count()).select_from(Job)) == 0
    assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_a_failure_after_the_insert_adds_nobody(
    payers: Payers, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise RuntimeError("no audit event")

    monkeypatch.setattr(audit, "record", fail)
    assert code(payers.load("name,amount\nSami,5")) == (500, "internal_error")
    assert request_count(db) == 0


@pytest.mark.usefixtures("frozen_limits")
def test_payer_lists_are_limited(payers: Payers, db: Session) -> None:
    assert code(payers.load(b"x" * 1_000_001)) == (413, "payer_file_too_large")
    for _ in range(29):  # the refused file above counts too
        hit(db, f"payer-import:{payers.owner.id}", 30, timedelta(hours=1))
    assert code(payers.load("name,amount\nSami,5")) == (429, "rate_limited")


def test_a_code_that_is_already_used_is_replaced(
    payers: Payers, make: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    used = make.request(payers.collection).reference
    fresh = [new_code() for _ in range(3)]
    codes = iter([used, fresh[0], used, fresh[1], fresh[2], *(new_code() for _ in range(50))])
    monkeypatch.setattr(service, "new_code", lambda: next(codes))
    items = payers.load("name,amount\nA,5\nB,5\nC,5").json()["items"]
    assert {item["reference"] for item in items} == set(fresh)


def test_a_code_taken_at_the_same_moment_is_replaced(
    payers: Payers, make: Factory, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    free_codes = service._free_codes
    taken: list[str] = []

    def lose_the_race(session: Session, organisation_id: uuid.UUID, count: int) -> list[str]:
        found = free_codes(session, organisation_id, count)
        if not taken:
            taken.append(found[-1])
            with get_sessionmaker()() as other:
                Factory(other).request(payers.collection, reference=found[-1])
        return found

    monkeypatch.setattr(service, "_free_codes", lose_the_race)
    response = payers.load("name,amount\nA,5\nB,5\nC,5")
    assert response.status_code == 201, response.text
    assert taken[0] not in {item["reference"] for item in response.json()["items"]}
    assert request_count(db) == 4


# One payer


def test_adding_a_payer_normalises_and_audits_without_names(payers: Payers, db: Session) -> None:
    created = payers.add(payer_name="  Sami   Ali ", phone="٠٧٩ ١٢٣ ٤٥٦٧", email="sami@example.com")
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["payer_name"], body["phone"], body["status"]) == ("Sami Ali", "+962791234567", "unpaid")
    assert (body["amount_due"], body["paid"], body["remaining"]) == ("15.000", "0.000", "15.000")
    token = body["page_url"].rsplit("/", 1)[1]
    row = db.get_one(PaymentRequest, uuid.UUID(body["id"]))
    assert row.page_token_hash == hash_token(token)
    assert "page_url" not in payers.page()["items"][0]
    [event] = db.scalars(select(AuditEvent))
    logged = json.dumps([event.before, event.after])
    assert not any(secret in logged for secret in ("Sami", "79123", "sami@", token))


@pytest.mark.parametrize(
    "body",
    [
        {"amount_due": "0"},
        {"amount_due": "-1"},
        {"amount_due": "1.2345"},
        {"amount_due": 1.5},
        {"amount_due": "12,500"},
        {"amount_due": "1000000000"},
        {"amount_due": "NaN"},
        {"payer_name": ""},
        {"payer_name": "a\x00b"},
        {"payer_name": "\ud800"},
        {"payer_name": "x" * 201},
        {"phone": "12"},
        {"phone": "0791234567\x00"},
        {"email": "no"},
        {"email": "a\x00@example.com"},
    ],
)
def test_bad_input_is_refused_without_repeating_it(body: dict[str, Any], payers: Payers, db: Session) -> None:
    response = payers.caller.post(
        payers.base,
        content=json.dumps({"payer_name": "Sami Ali", "amount_due": "15.000", **body}),
        headers={"content-type": "application/json"},
    )
    assert code(response) == (422, "invalid_input")
    assert request_count(db) == 0


def test_an_amount_or_a_price_option_of_this_collection_is_needed(payers: Payers, make: Factory) -> None:
    assert code(payers.add(amount_due=None)) == (422, "amount_missing")
    assert code(payers.add(price_option_id=str(uuid.uuid4()))) == (404, "price_option_unknown")


def test_edits_change_only_what_was_sent(payers: Payers, db: Session) -> None:
    created = payers.add(phone="0791234567", email="sami@example.com").json()
    edited = payers.edit(created["id"], amount_due="20.000", phone=None).json()
    assert (edited["amount_due"], edited["phone"], edited["email"]) == ("20.000", None, "sami@example.com")
    assert edited["payer_name"] == "Sami Ali"
    assert edited["reference"] == created["reference"]
    before = db.scalar(select(func.count()).select_from(AuditEvent))
    db.rollback()
    assert payers.edit(created["id"], amount_due="20").status_code == 200
    assert db.scalar(select(func.count()).select_from(AuditEvent)) == before
    for body in ({"payer_name": None}, {"amount_due": None}, {"amount_due": "0"}, {"phone": "1"}):
        assert code(payers.edit(created["id"], **body)) == (422, "invalid_input")
    payers.edit(created["id"], reference="TQ-000000", claimed_at="2026-01-01T00:00:00Z", status="paid")
    [item] = payers.page()["items"]
    assert (item["reference"], item["claimed_at"], item["status"]) == (created["reference"], None, "unpaid")


def test_a_cancelled_payer_cannot_change(payers: Payers) -> None:
    request_id = payers.add().json()["id"]
    cancelled = payers.act(request_id, "cancel").json()
    assert (cancelled["status"], cancelled["remaining"]) == ("cancelled", "0.000")
    for response in (
        payers.act(request_id, "cancel"),
        payers.act(request_id, "new-link"),
        payers.edit(request_id, amount_due="1"),
    ):
        assert code(response) == (409, "payment_request_cancelled")


def test_payers_of_another_organisation_do_not_exist(
    client: TestClient, make: Factory, payers: Payers
) -> None:
    request_id = payers.add().json()["id"]
    organisation = make.organisation()
    other = Payers(
        make.caller(client, make.member(organisation)), organisation, make.collection(organisation)
    )
    for response in (
        other.edit(request_id, amount_due="1"),
        other.act(request_id, "cancel"),
        other.act(request_id, "new-link"),
        other.caller.get(f"{other.organisation}/collections/{payers.collection.id}/payment-requests"),
        other.caller.post(
            f"{other.organisation}/collections/{payers.collection.id}/payment-requests",
            json={"payer_name": "X", "amount_due": "1"},
        ),
    ):
        assert code(response) == (404, "not_found")
    assert code(other.caller.get(other.base, params={"cursor": request_id})) == (404, "not_found")


# List


NAMES = [
    "ليلى أحمد",
    "أحمد سالم",
    "احمد سالم",
    "Sami Ali",
    "sami ali",
    "سامي",
    "Ali-1",
    "Ali 1",
    "آدم",
    "Żaneta",
]


def test_paging_shows_every_payer_once_also_with_equal_and_arabic_names(
    payers: Payers, make: Factory
) -> None:
    made = Counter(
        str(make.request(payers.collection, payer_name=name).id) for name in NAMES for _ in range(5)
    )
    whole = payers.page(limit=100)
    assert whole["next_cursor"] is None
    order = [item["id"] for item in whole["items"]]
    assert Counter(order) == made
    for limit in (1, 7, 25, 50):
        assert [item["id"] for item in payers.all(limit=limit)] == order


def test_a_payer_renamed_between_two_pages_does_not_stop_the_list(payers: Payers, make: Factory) -> None:
    for name in "abcdef":
        make.request(payers.collection, payer_name=name)
    first = payers.page(limit=3)
    payers.edit(first["next_cursor"], payer_name="bb")
    rest = payers.page(limit=10, cursor=first["next_cursor"])
    assert {"d", "e", "f"} <= {item["payer_name"] for item in rest["items"]}


@pytest.fixture
def one_of_each(payers: Payers, make: Factory, db: Session) -> dict[str, uuid.UUID]:
    organisation_id = payers.collection.organisation_id
    statement = make.statement(payers.owner)
    ids = {}
    for status, paid, refund in (
        ("unpaid", None, None),
        ("partial", "14.999", None),
        ("paid", "15.000", None),
        ("overpaid", "15.001", None),
        ("refunded", "15.000", "15.000"),
        ("cancelled", "15.000", None),
        ("claimed", None, None),
    ):
        values: dict[str, Any] = {"payer_name": status}
        if status == "cancelled":
            values["cancelled_at"] = datetime.now(UTC)
        if status in ("claimed", "partial", "cancelled"):
            values["claimed_at"] = datetime.now(UTC)
        request = make.request(payers.collection, "15.000", **values)
        ids[status] = request.id
        if paid:
            transaction = make.transaction(statement, paid)
            db.add(
                Allocation(
                    organisation_id=organisation_id,
                    transaction_id=transaction.id,
                    request_id=request.id,
                    amount=Decimal(paid),
                    source="manual",
                )
            )
        if refund:
            db.add(
                RefundRecord(organisation_id=organisation_id, request_id=request.id, amount=Decimal(refund))
            )
        db.commit()
    return ids


def test_every_status_filter_finds_exactly_its_payers(
    payers: Payers, one_of_each: dict[str, uuid.UUID]
) -> None:
    everyone = payers.page()["items"]
    assert len(everyone) == 7
    for status in STATUSES:
        expected = {item["id"] for item in everyone if item["status"] == status}
        assert {item["id"] for item in payers.page(status=status)["items"]} == expected
        assert str(one_of_each[status]) in expected
    assert [item["id"] for item in payers.page(status="claimed")["items"]] == [str(one_of_each["claimed"])]
    assert code(payers.caller.get(payers.base, params={"status": "late"})) == (422, "invalid_input")


def test_search_finds_names_codes_and_phones_but_treats_symbols_as_text(payers: Payers) -> None:
    created = payers.add(payer_name="100% Sami_Ali", phone="0791234567", email="who@example.com").json()
    payers.add(payer_name="ليلى", phone="0780000000")
    typed = created["reference"].replace("-", " ").lower()
    for term in ("sami_", "100%", created["reference"], typed, "0791234567", "٠٧٩١٢٣", "who@"):
        assert [item["id"] for item in payers.page(q=term)["items"]] == [created["id"]], term
    for term in ("samixali", "\\", "' OR 1=1 --"):
        assert payers.page(q=term)["items"] == [], term
    assert len(payers.page(q="\x00")["items"]) == 2


def test_a_viewer_sees_masked_contacts_and_cannot_search_or_change_them(
    client: TestClient, make: Factory, payers: Payers, db: Session
) -> None:
    created = payers.add(phone="0791234567", email="sami@example.com").json()
    viewer = Payers(make.caller(client, make.member(payers.owner, "viewer")), payers.owner, payers.collection)
    page = viewer.caller.get(viewer.base)
    [item] = page.json()["items"]
    assert (item["phone"], item["email"]) == ("07••••••67", "s•••@•••")
    assert "12345" not in page.text
    assert "example.com" not in page.text
    for term in ("0791234567", "1234", "example.com", "sami@"):
        assert viewer.page(q=term)["items"] == [], term
    for response in (
        viewer.add(),
        viewer.load("name,amount\nA,5"),
        viewer.edit(created["id"], phone=None),
        viewer.act(created["id"], "cancel"),
        viewer.act(created["id"], "new-link"),
    ):
        assert code(response) == (403, "forbidden")


# Races


@pytest.mark.parametrize("way", ["add", "import"])
def test_no_payer_slips_into_a_collection_that_is_closing(way: str, payers: Payers, db: Session) -> None:
    run = (lambda: payers.add()) if way == "add" else (lambda: payers.load("name,amount\nSami,5"))
    with get_sessionmaker()() as closing:
        closing.execute(
            text("UPDATE collections SET status = 'closed' WHERE id = :id"), {"id": payers.collection.id}
        )
        thread, results = in_thread(run)
        thread.join(0.4)
        assert thread.is_alive()
        closing.commit()
    finish(thread)
    assert code(results[0]) == (409, "collection_closed")
    assert request_count(db) == 0


def test_an_edit_and_a_confirmation_at_once_both_count(payers: Payers, make: Factory, db: Session) -> None:
    statement = make.statement(payers.owner)
    for _ in range(5):
        request = make.request(payers.collection, "15.000")
        transaction = make.transaction(statement, "15.000")
        together = threading.Barrier(2, timeout=10)

        def edit(request_id: uuid.UUID = request.id, barrier: threading.Barrier = together) -> Response:
            barrier.wait()
            return payers.edit(request_id, amount_due="20.000")

        def confirm(
            request_id: uuid.UUID = request.id,
            transaction_id: uuid.UUID = transaction.id,
            barrier: threading.Barrier = together,
        ) -> Response:
            barrier.wait()
            return payers.caller.post(
                f"{payers.organisation}/review/{transaction_id}/confirm",
                json={"allocations": [{"request_id": str(request_id), "amount": "15.000"}]},
            )

        threads = [in_thread(edit), in_thread(confirm)]
        finish(*(thread for thread, _ in threads))
        assert [results[0].status_code for _, results in threads] == [200, 200]
        item = next(item for item in payers.page()["items"] if item["id"] == str(request.id))
        assert (item["amount_due"], item["paid"], item["status"]) == ("20.000", "15.000", "partial")


def test_two_cancels_at_once_are_one_cancellation(payers: Payers, db: Session) -> None:
    request_id = payers.add().json()["id"]
    together = threading.Barrier(2, timeout=10)

    def cancel() -> Response:
        together.wait()
        return payers.act(request_id, "cancel")

    threads = [in_thread(cancel), in_thread(cancel)]
    finish(*(thread for thread, _ in threads))
    assert sorted(results[0].status_code for _, results in threads) == [200, 409]
    db.rollback()
    cancelled = select(func.count()).where(AuditEvent.action == "payment_request.cancelled")
    assert db.scalar(cancelled) == 1
