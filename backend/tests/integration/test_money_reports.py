"""Dashboard, reports, Excel files and review counts against a second calculation in plain Python."""

import random
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.matching.reference import new_code
from app.models import Allocation, Collection, MatchSuggestion, PaymentRequest, RefundRecord, Transaction
from tests.factories import Caller, Factory
from tests.integration.money_checks import World, assert_money_is_sound
from tests.integration.test_money_allocations import confirm, paid, refund, run

D = Decimal
AMMAN = ZoneInfo("Asia/Amman")
FIRST = date(2026, 3, 1)
DAYS = 40


def money(value: Decimal | int) -> str:
    return f"{D(value):.3f}"


@dataclass
class Books:
    """The rows as they were made, before any query."""

    collections: list[Collection] = field(default_factory=list)
    requests: list[PaymentRequest] = field(default_factory=list)
    transactions: list[Transaction] = field(default_factory=list)
    allocations: list[Allocation] = field(default_factory=list)
    refunds: list[RefundRecord] = field(default_factory=list)
    suggestions: list[MatchSuggestion] = field(default_factory=list)


def random_books(db: Session, world: World, seed: int, transfers: int = 400) -> Books:
    rng = random.Random(seed)
    books = Books()

    def amount(most: int = 60_000) -> Decimal:
        return D(rng.choice([rng.randint(1, most), 15_000, 25_000, 1])) / 1000

    for number, status in enumerate(["open", "closed", "draft", "open"]):
        books.collections.append(
            world.make.collection(world.organisation, title=f"=Trip {number}", status=status)
        )
    for _ in range(250):
        books.requests.append(
            PaymentRequest(
                id=uuid.uuid4(),
                organisation_id=world.id,
                collection_id=rng.choice(books.collections[:3]).id,  # the last one stays empty
                payer_name=rng.choice(["Example Payer", "=1+1", "دافع تجريبي", "#N/A"]),
                amount_due=amount(),
                reference=new_code(),
                page_token_hash=uuid.uuid4().hex,
                cancelled_at=datetime.now(UTC) if rng.random() < 0.15 else None,
                claimed_at=datetime.now(UTC) if rng.random() < 0.3 else None,
            )
        )
    paid_so_far: defaultdict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for _ in range(transfers):
        midnight = datetime.combine(FIRST + timedelta(days=rng.randrange(DAYS)), time(), AMMAN)
        offset = rng.choice(
            [timedelta(0), timedelta(microseconds=-1), timedelta(seconds=rng.randrange(86_400))]
        )
        transaction = Transaction(
            id=uuid.uuid4(),
            organisation_id=world.id,
            import_id=world.statement.id,
            amount=amount(),
            direction="out" if rng.random() < 0.15 else "in",
            booked_at=midnight + offset,
            fingerprint=uuid.uuid4().hex,
        )
        books.transactions.append(transaction)
        if transaction.direction == "out":
            continue
        rest = transaction.amount
        for request in rng.sample(books.requests, rng.choice([0, 0, 1, 1, 2, 5])):
            share = min(rest, rng.choice([rest, amount(), request.amount_due]))
            if share <= 0:
                break
            reversed_at = datetime.now(UTC) if rng.random() < 0.2 else None
            books.allocations.append(
                Allocation(
                    organisation_id=world.id,
                    transaction_id=transaction.id,
                    request_id=request.id,
                    amount=share,
                    source="manual",
                    created_by=world.owner,
                    reversed_at=reversed_at,
                )
            )
            if reversed_at is None:
                rest -= share
                paid_so_far[request.id] += share
        if rest > 0 and rng.random() < 0.2:
            transaction.dismissed_at = datetime.now(UTC)
        for request in rng.sample(books.requests, rng.choice([0, 0, 1, 3])):
            books.suggestions.append(
                MatchSuggestion(
                    organisation_id=world.id,
                    transaction_id=transaction.id,
                    request_id=request.id,
                    rule="M6",
                    amount=transaction.amount,
                    score=50,
                    reasons=[],
                    engine_version="1",
                    status=rng.choice(["open", "accepted", "rejected", "superseded"]),
                )
            )
    for request_id, total in paid_so_far.items():
        if rng.random() < 0.3:
            for part in (total,) if rng.random() < 0.5 else (total / 2, total / 4):
                refunded = part.quantize(D("0.001"), rounding="ROUND_DOWN")
                if refunded > 0:
                    books.refunds.append(
                        RefundRecord(
                            organisation_id=world.id,
                            request_id=request_id,
                            amount=refunded,
                            created_by=world.owner,
                        )
                    )
    db.add_all([*books.requests, *books.transactions])
    db.flush()
    db.add_all([*books.allocations, *books.refunds, *books.suggestions])
    db.commit()
    return books


@dataclass
class Line:
    request: PaymentRequest
    paid: Decimal
    refunded: Decimal

    @property
    def cancelled(self) -> bool:
        return self.request.cancelled_at is not None

    @property
    def owed(self) -> Decimal:
        return D(0) if self.cancelled else max(D(0), self.request.amount_due - self.paid)

    @property
    def status(self) -> str:
        if self.cancelled:
            return "cancelled"
        if self.paid == 0:
            return "refunded" if self.refunded else "unpaid"
        if self.paid == self.request.amount_due:
            return "paid"
        return "partial" if self.paid < self.request.amount_due else "overpaid"


def lines_of(books: Books, collection_id: uuid.UUID | None = None) -> list[Line]:
    lines = []
    for request in books.requests:
        if collection_id in (None, request.collection_id):
            given = sum(
                (a.amount for a in books.allocations if a.request_id == request.id and not a.reversed_at),
                D(0),
            )
            back = sum((r.amount for r in books.refunds if r.request_id == request.id), D(0))
            lines.append(Line(request, given - back, back))
    return lines


def totals_of(lines: list[Line]) -> dict[str, str]:
    active = [line for line in lines if not line.cancelled]
    return {
        "expected": money(sum(line.request.amount_due for line in active)),
        "collected": money(sum(line.paid for line in active)),
        "outstanding": money(sum(line.owed for line in active)),
        "overpaid": money(sum(max(D(0), line.paid - line.request.amount_due) for line in active)),
        "refunded": money(sum(line.refunded for line in lines)),
        "paid_on_cancelled": money(sum(line.paid for line in lines if line.cancelled)),
    }


def reconciliation_of(books: Books, first: date | None, last: date | None) -> dict[str, Any]:
    def part() -> dict[str, Any]:
        return {"count": 0, "amount": D(0)}

    parts: defaultdict[str, dict[str, Any]] = defaultdict(part)
    collections: dict[uuid.UUID, dict[str, Any]] = {}
    requests = {r.id: r for r in books.requests}
    suggested = {s.transaction_id for s in books.suggestions if s.status == "open"}

    def add(name: str, amount: Decimal) -> None:
        parts[name]["count"] += 1
        parts[name]["amount"] += amount

    for t in books.transactions:
        day = t.booked_at.astimezone(AMMAN).date()
        if (first and day < first) or (last and day > last):
            continue
        if t.direction == "out":
            add("outgoing", t.amount)
            continue
        add("incoming", t.amount)
        shares = [a for a in books.allocations if a.transaction_id == t.id and not a.reversed_at]
        for collection_id in {requests[a.request_id].collection_id for a in shares}:
            row = collections.setdefault(collection_id, {"count": 0, "amount": D(0), "on_cancelled": D(0)})
            row["count"] += 1
        for a in shares:
            row = collections[requests[a.request_id].collection_id]
            row["amount"] += a.amount
            if requests[a.request_id].cancelled_at:
                row["on_cancelled"] += a.amount
        rest = t.amount - sum(a.amount for a in shares)
        if rest:
            state = "unmatched"
            if t.dismissed_at:
                state = "dismissed"
            elif shares:
                state = "partly_allocated"
            elif t.id in suggested:
                state = "in_review"
            add(state, rest)

    def shown(values: dict[str, Any]) -> dict[str, Any]:
        return {k: money(v) if isinstance(v, Decimal) else v for k, v in values.items()}

    names = ("incoming", "partly_allocated", "in_review", "unmatched", "dismissed", "outgoing")
    return {
        **{name: shown(parts[name]) for name in names},
        "allocated": {str(k): shown(v) for k, v in collections.items()},
        "explained": shown(parts["incoming"])["amount"],
        "difference": "0.000",
    }


def as_calculated(answer: dict[str, Any]) -> dict[str, Any]:
    allocated = {
        row["collection_id"]: {k: row[k] for k in ("count", "amount", "on_cancelled")}
        for row in answer["allocated"]
    }
    assert len(allocated) == len(answer["allocated"])
    return {**answer, "allocated": allocated}


def signed_in(client: TestClient, world: World) -> tuple[Caller, str]:
    user = world.make.member(world.organisation)
    return world.make.caller(client, user), f"/organisations/{world.id}"


def sheet(content: bytes) -> list[list[Any]]:
    [found] = load_workbook(BytesIO(content)).worksheets
    return [list(row) for row in found.iter_rows(values_only=True)]


def all_items(caller: Caller, path: str, **params: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    while True:
        page = caller.get(path, params=params).json()
        items += page["items"]
        if not page["next_cursor"]:
            return items
        params["cursor"] = page["next_cursor"]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_report_equals_the_second_calculation(
    client: TestClient, make: Factory, db: Session, seed: int
) -> None:
    world, neighbour = World(make), World(make)
    books = random_books(db, world, seed)
    random_books(db, neighbour, seed + 100, transfers=60)
    owner, base = signed_in(client, world)

    # Dashboard, for everything and for each collection.
    everything = owner.get(f"{base}/dashboard").json()
    for collection_id in [None, *(c.id for c in books.collections)]:
        lines = lines_of(books, collection_id)
        answer = owner.get(
            f"{base}/dashboard", params={"collection_id": str(collection_id)} if collection_id else {}
        ).json()
        assert answer["totals"] == totals_of(lines)
        assert answer["counts"] == {
            status: sum(line.status == status for line in lines)
            for status in ("unpaid", "partial", "paid", "overpaid", "refunded", "cancelled")
        }
        assert answer["claimed"] == sum(
            line.status == "unpaid" and line.request.claimed_at is not None for line in lines
        )
        if collection_id:
            path = f"{base}/collections/{collection_id}/payment-requests"
            for status, count in [*answer["counts"].items(), ("claimed", answer["claimed"])]:
                assert len(all_items(owner, path, status=status)) == count
        owing = {str(line.request.id): line for line in lines if line.owed}
        assert answer["owing_count"] == len(owing)
        assert len(answer["owing"]) == min(8, len(owing))
        for item in answer["owing"]:
            assert item["remaining"] == money(owing[item["id"]].owed)
        assert answer["review"] == everything["review"]
        assert D(answer["totals"]["expected"]) == (
            D(answer["totals"]["collected"])
            + D(answer["totals"]["outstanding"])
            - D(answer["totals"]["overpaid"])
        )
    by_collection = {c["id"]: c for c in everything["collections"]}
    assert set(by_collection) == {str(c.id) for c in [*books.collections, world.collection]}
    for collection in books.collections:
        expected = totals_of(lines_of(books, collection.id))
        assert {k: by_collection[str(collection.id)][k] for k in expected} == expected

    # The review queue: counts, lists and dashboard agree.
    counts = owner.get(f"{base}/review/counts").json()
    assert everything["review"] == {k: counts[k] for k in ("suggested", "unmatched")}
    suggested = {s.transaction_id for s in books.suggestions if s.status == "open"}
    given: defaultdict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for a in books.allocations:
        given[a.transaction_id] += 0 if a.reversed_at else a.amount
    waiting = {
        t.id: money(t.amount - given[t.id])
        for t in books.transactions
        if t.direction == "in" and not t.dismissed_at and t.amount > given[t.id]
    }
    expected_lists = {
        "suggested": {str(i): rest for i, rest in waiting.items() if i in suggested},
        "unmatched": {str(i): rest for i, rest in waiting.items() if i not in suggested},
        "dismissed": {str(t.id): money(t.amount - given[t.id]) for t in books.transactions if t.dismissed_at},
    }
    for state, expected_items in expected_lists.items():
        items = all_items(owner, f"{base}/review", state=state)
        assert {i["transaction"]["id"]: i["transaction"]["remaining"] for i in items} == expected_items
        assert len(items) == counts[state] == len(expected_items)

    # Reconciliation, for all time and for several periods.
    rng = random.Random(seed)
    periods: list[tuple[date | None, date | None]] = [(None, None), (FIRST, None), (None, FIRST)]
    for _ in range(6):
        start = FIRST + timedelta(days=rng.randrange(-1, DAYS))
        periods.append((start, start + timedelta(days=rng.randrange(6))))
    for first, last in periods:
        params = {k: v.isoformat() for k, v in (("from", first), ("to", last)) if v}
        answer = owner.get(f"{base}/reports/reconciliation", params=params).json()
        assert as_calculated(answer) == reconciliation_of(books, first, last), (first, last)


def test_consecutive_days_add_up_to_the_whole_period(client: TestClient, make: Factory, db: Session) -> None:
    world = World(make)
    random_books(db, world, 5, transfers=200)
    owner, base = signed_in(client, world)
    path = f"{base}/reports/reconciliation"
    whole = owner.get(path).json()
    total, count = D(0), 0
    for offset in range(-1, DAYS + 1):
        day = (FIRST + timedelta(days=offset)).isoformat()
        answer = owner.get(path, params={"from": day, "to": day}).json()
        assert answer["difference"] == "0.000"
        total += D(answer["incoming"]["amount"])
        count += answer["incoming"]["count"]
    assert (money(total), count) == (whole["incoming"]["amount"], whole["incoming"]["count"])


@pytest.mark.parametrize("day", [date(2026, 7, 1), date(2021, 1, 15), date(2021, 7, 15)])
def test_a_day_begins_and_ends_at_midnight_in_amman(client: TestClient, make: Factory, day: date) -> None:
    """Jordan was at UTC+2 in the winter of 2021 and is at UTC+3 all year now."""
    world = World(make)
    midnight = datetime.combine(day, time(), AMMAN).astimezone(UTC)
    next_midnight = datetime.combine(day + timedelta(days=1), time(), AMMAN).astimezone(UTC)
    assert midnight.hour == (22 if day == date(2021, 1, 15) else 21)
    instant = timedelta(microseconds=1)
    world.transfer("1.000", booked_at=midnight - instant)
    world.transfer("2.000", booked_at=midnight)
    world.transfer("4.000", booked_at=next_midnight - instant)
    world.transfer("8.000", booked_at=next_midnight)
    owner, base = signed_in(client, world)
    path = f"{base}/reports/reconciliation"
    text = day.isoformat()
    answers = [
        owner.get(path, params=params).json()["incoming"]["amount"]
        for params in ({"from": text, "to": text}, {"to": text}, {"from": text})
    ]
    assert answers == ["6.000", "7.000", "14.000"]


def test_a_period_that_ends_before_it_begins_is_refused(client: TestClient, make: Factory) -> None:
    owner, base = signed_in(client, World(make))
    answer = owner.get(f"{base}/reports/reconciliation", params={"from": "2026-03-02", "to": "2026-03-01"})
    assert (answer.status_code, answer.json()["error"]["code"]) == (422, "invalid_period")


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_excel_files_hold_the_same_numbers(
    client: TestClient, make: Factory, db: Session, language: str
) -> None:
    world = World(make)
    books = random_books(db, world, 11)
    owner, base = signed_in(client, world)
    collection = books.collections[0]

    report = owner.get(f"{base}/reports/collections/{collection.id}").json()
    lines = {str(line.request.id): line for line in lines_of(books, collection.id)}
    assert report["totals"] == totals_of(list(lines.values()))
    assert {i["id"] for i in report["items"]} == set(lines)
    assert len(report["items"]) == len(lines)
    owes = [line.owed > 0 for line in (lines[i["id"]] for i in report["items"])]
    assert owes == sorted(owes, reverse=True), "those who still owe come first"
    assert report["owing_count"] == sum(owes)
    for item in report["items"]:
        line = lines[item["id"]]
        assert (item["paid"], item["remaining"], item["status"]) == (
            money(line.paid),
            money(line.owed),
            line.status,
        )

    export = owner.get(f"{base}/reports/collections/{collection.id}/export", params={"language": language})
    rows = sheet(export.content)
    assert rows[0][1] == "'=Trip 0"
    assert [money(D(str(row[1]))) for row in rows[4:10]] == [
        report["totals"][k]
        for k in ("expected", "collected", "outstanding", "overpaid", "refunded", "paid_on_cancelled")
    ]
    payers = rows[12:]
    assert len(payers) == len(report["items"])
    for row, item in zip(payers, report["items"], strict=True):
        assert row[0] == ("'=1+1" if item["payer_name"] == "=1+1" else item["payer_name"])
        assert row[1] == item["reference"]
        assert [money(D(str(v))) for v in row[2:5]] == [item["amount_due"], item["paid"], item["remaining"]]
        assert bool(row[6]) == (item["claimed_at"] is not None)
    assert len({row[5] for row in payers}) == len({item["status"] for item in report["items"]})

    period = {"from": "2026-03-05", "to": "2026-03-20"}
    answer = owner.get(f"{base}/reports/reconciliation", params=period).json()
    rows = sheet(
        owner.get(f"{base}/reports/reconciliation/export", params={**period, "language": language}).content
    )
    assert [rows[1][1], rows[2][1]] == list(period.values())
    numbers = [(row[1], money(D(str(row[2])))) for row in rows[6:] if row[2] is not None]
    parts = ("partly_allocated", "in_review", "unmatched", "dismissed")
    assert numbers == [
        (answer["incoming"]["count"], answer["incoming"]["amount"]),
        *((part["count"], part["amount"]) for part in answer["allocated"]),
        *((answer[part]["count"], answer[part]["amount"]) for part in parts),
        (None, answer["explained"]),
        (None, answer["difference"]),
        (answer["outgoing"]["count"], answer["outgoing"]["amount"]),
    ]


def test_an_empty_organisation_has_zeros_everywhere(client: TestClient, make: Factory) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    base = f"/organisations/{organisation.id}"
    dashboard = owner.get(f"{base}/dashboard").json()
    assert set(dashboard["totals"].values()) == {"0.000"}
    assert set(dashboard["counts"].values()) == {0}
    assert dashboard["review"] == {"suggested": 0, "unmatched": 0}
    answer = owner.get(f"{base}/reports/reconciliation").json()
    assert (answer["incoming"], answer["difference"]) == ({"count": 0, "amount": "0.000"}, "0.000")
    assert owner.get(f"{base}/reports/reconciliation/export").status_code == 200


def test_totals_may_be_larger_than_one_amount_can_be(client: TestClient, make: Factory) -> None:
    world = World(make)
    most = "999999999.999"
    for _ in range(3):
        request = world.request(most)
        paid(world, world.transfer(most), request, most)
    owner, base = signed_in(client, world)
    assert owner.get(f"{base}/dashboard").json()["totals"]["collected"] == "2999999999.997"
    assert owner.get(f"{base}/reports/reconciliation").json()["explained"] == "2999999999.997"
    [collection] = owner.get(f"{base}/collections").json()["items"]
    assert "2999999999.997" in str(collection)


def test_reports_through_the_services_agree_after_a_refund_and_a_split(
    client: TestClient, make: Factory
) -> None:
    world = World(make)
    a, b = world.request("10.000"), world.request("10.000")
    run(confirm(world, world.transfer("25.000"), (a, "10.000"), (b, "12.000")))
    run(refund(world, b, "12.000"))
    owner, base = signed_in(client, world)
    totals = owner.get(f"{base}/dashboard").json()["totals"]
    assert totals == {
        "expected": "20.000",
        "collected": "10.000",
        "outstanding": "10.000",
        "overpaid": "0.000",
        "refunded": "12.000",
        "paid_on_cancelled": "0.000",
    }
    answer = owner.get(f"{base}/reports/reconciliation").json()
    assert answer["partly_allocated"] == {"count": 1, "amount": "3.000"}
    assert answer["allocated"][0]["amount"] == "22.000"
    assert_money_is_sound(world.id)
