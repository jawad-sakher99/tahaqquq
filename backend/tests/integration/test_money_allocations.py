"""Confirm, split, undo and refund, one after the other and all at once."""

import uuid
from collections import Counter
from collections.abc import Callable
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.models import Allocation, PaymentRequest, Transaction
from app.services import allocations, payment_requests
from app.services.request_summary import RequestSummary, summaries
from tests.factories import Factory
from tests.integration.money_checks import (
    Action,
    World,
    assert_money_is_sound,
    overlap,
    settle,
    together,
)

D = Decimal


def confirm(world: World, transfer: Transaction, *shares: tuple[PaymentRequest, str]) -> Action:
    pairs = [(request.id, D(amount)) for request, amount in shares]
    return lambda session: allocations.confirm(session, world.id, world.owner, transfer.id, pairs)


def undo(world: World, allocation_id: uuid.UUID) -> Action:
    return lambda session: allocations.reverse(session, world.id, world.owner, allocation_id)


def refund(
    world: World, request: PaymentRequest, amount: str, refund_id: uuid.UUID | None = None, note: str = ""
) -> Action:
    """Without an id every call is another opened form."""
    return lambda session: allocations.record_refund(
        session, world.id, world.owner, request.id, refund_id or uuid.uuid4(), D(amount), note
    )


def run(action: Action) -> object:
    with get_sessionmaker()() as session:
        return action(session)


def code_of(action: Action) -> str:
    with pytest.raises(AppError) as caught:
        run(action)
    return caught.value.code


def paid(world: World, transfer: Transaction, request: PaymentRequest, amount: str) -> uuid.UUID:
    ids = run(confirm(world, transfer, (request, amount)))
    assert isinstance(ids, list)
    found: uuid.UUID = ids[0]
    return found


def summary(world: World, request: PaymentRequest) -> RequestSummary:
    with get_sessionmaker()() as session:
        return summaries(session, world.id, [request.id])[request.id]


# One after the other


def test_a_split_must_fit_and_a_refused_split_saves_nothing(make: Factory) -> None:
    world = World(make)
    transfer = world.transfer("30.000")
    a, b = world.request(), world.request()
    assert code_of(confirm(world, transfer, (a, "15.000"), (b, "15.001"))) == "allocation_exceeds_transaction"
    assert world.active() == []
    run(confirm(world, transfer, (a, "15.000"), (b, "15.000")))
    assert code_of(confirm(world, transfer, (world.request(), "0.001"))) == "already_allocated"
    assert_money_is_sound(world.id)


def test_the_rest_of_a_split_can_be_given_away_later_but_no_more(make: Factory) -> None:
    world = World(make)
    transfer = world.transfer("30.000")
    a, b = world.request(), world.request()
    run(confirm(world, transfer, (a, "10.000")))
    assert code_of(confirm(world, transfer, (a, "5.000"))) == "already_allocated"
    assert code_of(confirm(world, transfer, (b, "20.001"))) == "allocation_exceeds_transaction"
    run(confirm(world, transfer, (b, "20.000")))
    assert_money_is_sound(world.id)


def test_the_same_request_twice_in_one_split_is_refused(make: Factory) -> None:
    world = World(make)
    request = world.request()
    action = confirm(world, world.transfer("30.000"), (request, "10.000"), (request, "10.000"))
    assert code_of(action) == "duplicate_request"


def test_another_organisations_transfer_or_request_does_not_exist(make: Factory) -> None:
    world, other = World(make), World(make)
    mine, theirs = world.transfer(), other.transfer()
    assert code_of(confirm(world, theirs, (world.request(), "1.000"))) == "not_found"
    assert (
        code_of(confirm(world, mine, (world.request(), "1.000"), (other.request(), "1.000"))) == "not_found"
    )
    foreign = other.request()
    allocation = paid(other, theirs, foreign, "15.000")
    assert code_of(undo(world, allocation)) == "not_found"
    assert code_of(refund(world, foreign, "1.000")) == "not_found"
    assert_money_is_sound(world.id)
    assert_money_is_sound(other.id)


def test_outgoing_and_dismissed_transfers_cannot_be_confirmed(make: Factory) -> None:
    world = World(make)
    out, dismissed = world.transfer(direction="out"), world.transfer()
    run(lambda s: allocations.dismiss(s, world.id, world.owner, dismissed.id))
    assert code_of(confirm(world, out, (world.request(), "1.000"))) == "transaction_not_incoming"
    assert code_of(confirm(world, dismissed, (world.request(), "1.000"))) == "transaction_dismissed"
    run(lambda s: allocations.restore(s, world.id, world.owner, dismissed.id))
    run(confirm(world, dismissed, (world.request(), "15.000")))
    assert_money_is_sound(world.id)


def test_a_trigger_error_becomes_the_same_answer_as_the_check_before_it(make: Factory) -> None:
    world = World(make)
    transfer, out, foreign = world.transfer(), world.transfer(direction="out"), World(make).request()

    def skip_the_checks(transaction: Transaction, request: PaymentRequest, amount: str) -> Action:
        shares = [(transaction.id, request.id, D(amount))]
        return lambda s: allocations.add_allocations(s, world.id, world.owner, shares)

    assert code_of(skip_the_checks(transfer, world.request(), "15.001")) == "allocation_exceeds_transaction"
    assert code_of(skip_the_checks(out, world.request(), "1.000")) == "transaction_not_incoming"
    assert code_of(skip_the_checks(transfer, foreign, "1.000")) == "not_found"


@pytest.mark.parametrize("amount", ["0", "0.000", "-1.000", "1.0001", "NaN", "Infinity", "1e30", 5.5])
def test_the_api_refuses_amounts_that_are_not_money(
    client: TestClient, make: Factory, amount: str | float
) -> None:
    world = World(make)
    transfer, request = world.transfer(), world.request()
    owner = make.caller(client, make.member(world.organisation))
    base = f"/organisations/{world.id}"
    body = {"allocations": [{"request_id": str(request.id), "amount": amount}]}
    assert owner.post(f"{base}/review/{transfer.id}/confirm", json=body).status_code == 422
    paid(world, transfer, request, "15.000")
    answer = owner.post(
        f"{base}/payment-requests/{request.id}/refunds", json={"id": str(uuid.uuid4()), "amount": amount}
    )
    assert answer.status_code == 422
    assert_money_is_sound(world.id)


def test_undo_frees_the_money_once(make: Factory, run_jobs: Callable[[], int]) -> None:
    world = World(make)
    transfer, first, second = world.transfer(), world.request(), world.request()
    allocation = paid(world, transfer, first, "15.000")
    run(undo(world, allocation))
    assert code_of(undo(world, allocation)) == "already_reversed"
    assert summary(world, first).status == "unpaid"
    paid(world, transfer, second, "15.000")
    assert summary(world, second).status == "paid"
    settle(world, run_jobs)


def test_refunds_never_exceed_what_was_paid(make: Factory) -> None:
    world = World(make)
    request = world.request()
    assert code_of(refund(world, request, "0.001")) == "refund_exceeds_paid"
    allocation = paid(world, world.transfer(), request, "15.000")
    run(refund(world, request, "10.000"))
    assert code_of(refund(world, request, "5.001")) == "refund_exceeds_paid"
    assert summary(world, request).status == "partial"
    run(refund(world, request, "5.000"))
    assert summary(world, request).status == "refunded"
    assert code_of(undo(world, allocation)) == "refund_depends_on_allocation"
    assert_money_is_sound(world.id)


def test_the_same_refund_sent_again_is_one_record(client: TestClient, make: Factory) -> None:
    world = World(make)
    request = world.request()
    paid(world, world.transfer(), request, "15.000")
    owner = make.caller(client, make.member(world.organisation))
    path = f"/organisations/{world.id}/payment-requests/{request.id}/refunds"
    body = {"id": str(uuid.uuid4()), "amount": "15.000", "note": " Cash "}
    first, again = owner.post(path, json=body), owner.post(path, json=body)
    # The second one is answered although nothing is left to refund.
    assert (first.status_code, again.status_code) == (201, 201)
    assert first.json() == again.json()
    assert first.json()["id"] == body["id"]
    assert summary(world, request).paid == 0
    assert owner.post(path, json={"amount": "1.000"}).status_code == 422
    assert_money_is_sound(world.id)


@pytest.mark.parametrize("difference", ["amount", "note", "request", "organisation"])
def test_a_refund_id_cannot_be_used_for_something_else(make: Factory, difference: str) -> None:
    world, other = World(make), World(make)
    request = world.request()
    paid(world, world.transfer(), request, "15.000")
    refund_id = uuid.uuid4()
    run(refund(world, request, "5.000", refund_id))
    where = other if difference == "organisation" else world
    target = request
    if difference in ("request", "organisation"):
        target = where.request()
        paid(where, where.transfer(), target, "15.000")
    amount = "4.000" if difference == "amount" else "5.000"
    action = refund(where, target, amount, refund_id, "Cash" if difference == "note" else "")
    assert code_of(action) == "refund_id_used"
    assert_money_is_sound(world.id)
    assert_money_is_sound(other.id)


def test_many_clicks_on_one_refund_form_record_one_refund(make: Factory) -> None:
    world = World(make)
    request = world.request()
    paid(world, world.transfer(), request, "15.000")
    form = refund(world, request, "4.000", uuid.uuid4())
    outcomes = together([form] * 10)
    assert {o.name for o in outcomes} == {"ok"}
    assert summary(world, request).paid == D("11.000")
    assert_money_is_sound(world.id)


def test_one_refund_id_for_two_payments_at_once_is_an_answer_and_not_an_error(make: Factory) -> None:
    world = World(make)
    first_request, second_request = world.request(), world.request()
    for request in (first_request, second_request):
        paid(world, world.transfer(), request, "15.000")
    refund_id = uuid.uuid4()
    first, second = overlap(
        refund(world, first_request, "4.000", refund_id), refund(world, second_request, "4.000", refund_id)
    )
    assert (first.name, second.name) == ("ok", "refund_id_used")
    assert_money_is_sound(world.id)


def test_undo_is_possible_while_other_money_covers_the_refund(make: Factory) -> None:
    world = World(make)
    request = world.request()
    first = paid(world, world.transfer(), request, "15.000")
    second = paid(world, world.transfer(), request, "15.000")
    run(refund(world, request, "15.000"))
    run(undo(world, first))
    assert code_of(undo(world, second)) == "refund_depends_on_allocation"
    assert summary(world, request).status == "refunded"
    assert_money_is_sound(world.id)


@pytest.mark.parametrize(
    ("new_amount", "status", "remaining"),
    [("20.000", "partial", "5.000"), ("15.000", "paid", "0.000"), ("10.000", "overpaid", "0.000")],
)
def test_the_status_follows_an_amount_edited_after_payment(
    make: Factory, run_jobs: Callable[[], int], new_amount: str, status: str, remaining: str
) -> None:
    world = World(make)
    request = world.request()
    paid(world, world.transfer(), request, "15.000")
    run(
        lambda s: payment_requests.update_request(
            s,
            organisation_id=world.id,
            request_id=request.id,
            changes={"amount_due": D(new_amount)},
            actor_id=world.owner,
        )
    )
    now = summary(world, request)
    assert (now.status, now.paid, now.remaining) == (status, D("15.000"), D(remaining))
    settle(world, run_jobs)


def test_a_cancelled_request_keeps_its_money_and_a_person_may_add_more(make: Factory) -> None:
    world = World(make)
    request = world.request()
    paid(world, world.transfer("5.000"), request, "5.000")
    run(
        lambda s: payment_requests.cancel_request(
            s, organisation_id=world.id, request_id=request.id, actor_id=world.owner
        )
    )
    paid(world, world.transfer("10.000"), request, "10.000")
    now = summary(world, request)
    assert (now.status, now.paid, now.remaining) == ("cancelled", D("15.000"), D("0.000"))
    assert_money_is_sound(world.id)


# All at once


def test_fifty_people_confirm_one_whole_transfer_and_one_succeeds(
    make: Factory, run_jobs: Callable[[], int]
) -> None:
    world = World(make)
    transfer = world.transfer("15.000")
    requests = [world.request() for _ in range(50)]
    outcomes = together([confirm(world, transfer, (request, "15.000")) for request in requests])
    assert Counter(o.name for o in outcomes) == {"ok": 1, "already_allocated": 49}
    settle(world, run_jobs)


def test_a_double_click_fifty_times_is_one_confirmation(make: Factory) -> None:
    world = World(make)
    transfer, request = world.transfer("1000.000"), world.request()
    outcomes = together([confirm(world, transfer, (request, "15.000"))] * 50)
    assert Counter(o.name for o in outcomes) == {"ok": 1, "already_allocated": 49}
    assert_money_is_sound(world.id)


def test_fifty_splits_fill_a_transfer_exactly(make: Factory, run_jobs: Callable[[], int]) -> None:
    world = World(make)
    transfer = world.transfer("70.000")
    requests = [world.request() for _ in range(100)]
    outcomes = together(
        [
            confirm(world, transfer, (requests[2 * i], "3.000"), (requests[2 * i + 1], "4.000"))
            for i in range(50)
        ]
    )
    assert Counter(o.name for o in outcomes) == {"ok": 10, "already_allocated": 40}
    assert sum(a.amount for a in world.active()) == D("70.000")
    settle(world, run_jobs)


def test_fifty_uneven_shares_never_exceed_the_transfer(make: Factory) -> None:
    world = World(make)
    transfer = world.transfer("100.000")
    outcomes = together([confirm(world, transfer, (world.request(), f"{7 + i % 5}.001")) for i in range(50)])
    names = Counter(o.name for o in outcomes)
    assert set(names) <= {"ok", "allocation_exceeds_transaction", "already_allocated"}
    # Something is left, and nobody who was refused would still have fitted.
    left = D("100.000") - sum(a.amount for a in world.active())
    assert D(0) <= left < D("11.001")
    assert_money_is_sound(world.id)


def test_splits_that_name_the_same_requests_in_opposite_order_do_not_deadlock(make: Factory) -> None:
    world = World(make)
    a, b = world.request("1000.000"), world.request("1000.000")
    transfers = [world.transfer("2.000") for _ in range(40)]
    outcomes = together(
        [
            confirm(world, t, *([(a, "1.000"), (b, "1.000")] if i % 2 else [(b, "1.000"), (a, "1.000")]))
            for i, t in enumerate(transfers)
        ]
    )
    assert {o.name for o in outcomes} == {"ok"}
    assert summary(world, a).paid == summary(world, b).paid == D("40.000")
    assert_money_is_sound(world.id)


def test_two_people_undo_one_confirmation(make: Factory) -> None:
    world = World(make)
    allocation = paid(world, world.transfer(), world.request(), "15.000")
    outcomes = together([undo(world, allocation)] * 10)
    assert Counter(o.name for o in outcomes) == {"ok": 1, "already_reversed": 9}
    assert_money_is_sound(world.id)


def test_many_refunds_at_once_stop_at_what_was_paid(make: Factory) -> None:
    world = World(make)
    request = world.request()
    paid(world, world.transfer(), request, "15.000")
    outcomes = together([refund(world, request, "4.000")] * 20)
    assert Counter(o.name for o in outcomes) == {"ok": 3, "refund_exceeds_paid": 17}
    assert_money_is_sound(world.id)


@pytest.mark.parametrize("undo_first", [True, False])
def test_undo_against_refund_lets_only_the_first_through(make: Factory, undo_first: bool) -> None:
    world = World(make)
    request = world.request()
    allocation = paid(world, world.transfer(), request, "15.000")
    actions = [undo(world, allocation), refund(world, request, "0.001")]
    first, second = overlap(*(actions if undo_first else reversed(actions)))
    expected = "refund_exceeds_paid" if undo_first else "refund_depends_on_allocation"
    assert (first.name, second.name) == ("ok", expected)
    assert_money_is_sound(world.id)


def test_undoing_both_payments_of_a_refunded_request_at_once(make: Factory) -> None:
    world = World(make)
    request = world.request("30.000")
    ids = [paid(world, world.transfer(), request, "15.000") for _ in range(2)]
    run(refund(world, request, "15.000"))
    outcomes = together([undo(world, i) for i in ids])
    assert Counter(o.name for o in outcomes) == {"ok": 1, "refund_depends_on_allocation": 1}
    assert_money_is_sound(world.id)


def test_undo_and_a_new_confirmation_overlap(make: Factory) -> None:
    world = World(make)
    transfer = world.transfer()
    allocation = paid(world, transfer, world.request(), "15.000")
    first, second = overlap(undo(world, allocation), confirm(world, transfer, (world.request(), "15.000")))
    assert (first.name, second.name) == ("ok", "ok")
    assert len(world.active()) == 1
    assert_money_is_sound(world.id)


def test_everything_at_once_on_a_few_rows(make: Factory, run_jobs: Callable[[], int]) -> None:
    world = World(make)
    transfers = [world.transfer("30.000") for _ in range(3)]
    requests = [world.request() for _ in range(4)]
    started = [paid(world, transfers[i], requests[i], "10.000") for i in range(3)]
    actions: list[Action] = [undo(world, i) for i in started]
    actions += [refund(world, r, "6.000") for r in requests for _ in range(2)]
    actions += [
        confirm(world, transfers[i % 3], (requests[i % 4], "9.000"), (requests[(i + 1) % 4], "2.000"))
        for i in range(24)
    ]
    actions += [lambda s, t=t: allocations.dismiss(s, world.id, world.owner, t.id) for t in transfers]
    actions += [lambda s, t=t: allocations.restore(s, world.id, world.owner, t.id) for t in transfers]
    outcomes = together(actions)
    assert {o.name for o in outcomes} <= {
        "ok",
        "already_allocated",
        "allocation_exceeds_transaction",
        "transaction_dismissed",
        "refund_exceeds_paid",
        "refund_depends_on_allocation",
    }
    settle(world, run_jobs)


def test_undo_keeps_the_allocation_for_the_history(make: Factory, db: Session) -> None:
    world = World(make)
    allocation = paid(world, world.transfer(), world.request(), "15.000")
    run(undo(world, allocation))
    row = db.get_one(Allocation, allocation)
    assert (row.amount, row.source, row.created_by, row.reversed_by) == (
        D("15.000"),
        "manual",
        world.owner,
        world.owner,
    )
