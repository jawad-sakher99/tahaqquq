"""Two warnings for people: money that may have gone back, and a transfer that may be stored twice."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.models import PaymentRequest, Transaction
from tests.factories import Caller, Factory
from tests.integration.money_checks import World
from tests.integration.test_money_allocations import confirm, paid, refund, run, undo

# 09:00 in Amman
DAY = datetime(2026, 11, 10, 6, tzinfo=UTC)


class Screen:
    def __init__(self, client: TestClient, world: World) -> None:
        self.caller: Caller = world.make.caller(client, world.make.member(world.organisation))
        self.base = f"/organisations/{world.id}"

    def returned(self, collection_id: object = None) -> set[str]:
        params = {"collection_id": str(collection_id)} if collection_id else {}
        answer = self.caller.get(f"{self.base}/dashboard", params=params).json()["maybe_returned"]
        assert answer["count"] == len(answer["items"])
        return {item["id"] for item in answer["items"]}

    def repeated(self, state: str = "unmatched") -> dict[str, bool]:
        items = self.caller.get(f"{self.base}/review", params={"state": state}).json()["items"]
        return {item["transaction"]["id"]: item["transaction"]["may_repeat"] for item in items}


@pytest.fixture
def world(make: Factory) -> World:
    return World(make)


@pytest.fixture
def screen(client: TestClient, world: World) -> Screen:
    return Screen(client, world)


def pay(world: World, request: PaymentRequest, amount: str = "15.000") -> None:
    paid(world, world.transfer(amount, booked_at=DAY), request, amount)


def send_back(world: World, *requests: PaymentRequest, amount: str = "15.000", days: float = 1) -> None:
    note = "Returned " + " ".join(request.reference for request in requests)
    world.transfer(amount, note, direction="out", booked_at=DAY + timedelta(days=days))


def test_a_return_after_the_confirmation_is_shown_until_a_refund_covers_it(
    world: World, screen: Screen
) -> None:
    request, quiet = world.request("20.000"), world.request()
    for each in (request, quiet):
        pay(world, each)
    assert screen.returned() == set()
    send_back(world, request, amount="10.000")
    assert screen.returned() == {str(request.id)}
    run(refund(world, request, "9.999"))
    assert screen.returned() == {str(request.id)}
    run(refund(world, request, "0.001"))
    assert screen.returned() == set()
    send_back(world, request, amount="1.000", days=3)
    assert screen.returned() == {str(request.id)}


def test_an_undone_confirmation_needs_no_warning(world: World, screen: Screen) -> None:
    request = world.request()
    allocation = paid(world, world.transfer(booked_at=DAY), request, "15.000")
    send_back(world, request)
    assert screen.returned() == {str(request.id)}
    run(undo(world, allocation))
    assert screen.returned() == set()


@pytest.mark.parametrize(("days", "shown"), [(-1, False), (-0.3, True), (0, True)])
def test_only_money_that_went_out_on_the_same_day_or_later_counts(
    world: World, screen: Screen, days: float, shown: bool
) -> None:
    """A statement without times books every row at midnight, which is before a transfer with a time."""
    request = world.request()
    pay(world, request)
    send_back(world, request, days=days)
    assert screen.returned() == ({str(request.id)} if shown else set())


def test_one_return_for_two_payers_is_covered_by_both_refunds(world: World, screen: Screen) -> None:
    a, b = world.request("20.000"), world.request("20.000")
    run(confirm(world, world.transfer("40.000", booked_at=DAY), (a, "20.000"), (b, "20.000")))
    send_back(world, a, b, amount="30.000")
    assert screen.returned() == {str(a.id), str(b.id)}
    run(refund(world, a, "15.000"))
    assert screen.returned() == {str(a.id), str(b.id)}
    run(refund(world, b, "15.000"))
    assert screen.returned() == set()


def test_the_warning_stays_inside_its_collection_and_organisation(
    client: TestClient, make: Factory, world: World, screen: Screen
) -> None:
    neighbour = World(make)
    request = world.request()
    same_code = neighbour.request(reference=request.reference)
    pay(world, request)
    pay(neighbour, same_code)
    send_back(neighbour, same_code)
    assert screen.returned() == set()
    assert Screen(client, neighbour).returned() == {str(same_code.id)}
    send_back(world, request)
    assert screen.returned(world.collection.id) == {str(request.id)}
    assert screen.returned(make.collection(world.organisation).id) == set()


def test_the_dashboard_shows_five_and_counts_all(world: World, screen: Screen) -> None:
    for _ in range(7):
        request = world.request()
        pay(world, request)
        send_back(world, request)
    answer = screen.caller.get(f"{screen.base}/dashboard").json()["maybe_returned"]
    assert (answer["count"], len(answer["items"])) == (7, 5)


def twin(world: World, amount: str = "15.000", **values: Any) -> Transaction:
    defaults = {"note": "Fee", "sender_name": "Example Payer", "booked_at": DAY}
    statement = world.make.statement(world.organisation)
    return world.make.transaction(statement, amount, **{**defaults, **values})


@pytest.mark.parametrize(
    "other",
    [
        {"sender_name": ""},
        {"note": ""},
        {"note": " FEE ", "sender_name": "Else"},
        {"booked_at": DAY - timedelta(hours=9)},
    ],
)
def test_the_same_row_from_another_import_is_marked_on_both(
    world: World, screen: Screen, other: dict[str, Any]
) -> None:
    pair = {str(twin(world).id), str(twin(world, **other).id)}
    single = str(twin(world, "15.001").id)
    assert screen.repeated() == {**dict.fromkeys(pair, True), single: False}


@pytest.mark.parametrize(
    "other",
    [
        {"amount": "15.001"},
        {"booked_at": DAY - timedelta(hours=9, microseconds=1)},
        {"note": "Trip", "sender_name": "Else"},
        {"direction": "out"},
    ],
)
def test_a_different_row_is_not_marked(world: World, screen: Screen, other: dict[str, Any]) -> None:
    twin(world)
    twin(world, **other)
    assert set(screen.repeated().values()) == {False}


def test_rows_without_texts_and_rows_of_one_import_are_not_marked(world: World, screen: Screen) -> None:
    for _ in range(2):
        twin(world, note="", sender_name="")
        world.transfer("7.000", "Fee", booked_at=DAY)
    twin(World(world.make), "7.000")
    assert set(screen.repeated().values()) == {False}


def test_a_waiting_row_is_marked_when_its_twin_is_already_confirmed(world: World, screen: Screen) -> None:
    first, second = twin(world), twin(world)
    paid(world, first, world.request(), "15.000")
    assert screen.repeated() == {str(second.id): True}
