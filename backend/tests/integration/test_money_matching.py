"""The matching job: what it may confirm, and what happens when someone acts while it runs."""

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.importing.mapping import read_statement
from app.jobs.worker import run_next_job
from app.models import AuditEvent, Job, MatchSuggestion, Organisation, PaymentRequest, Transaction
from app.models.matching import Rule
from app.services import allocations, audit, collections, imports, matching, organisations, payment_requests
from app.services.allocations import MATCH_JOB, request_matching
from tests.factories import Factory
from tests.integration.money_checks import (
    Action,
    World,
    after_snapshot,
    after_step,
    assert_money_is_sound,
    overlap,
    run_matching,
    settle,
    together,
    under_the_jobs_locks,
)
from tests.integration.test_money_allocations import confirm, paid, refund, run, summary, undo

D = Decimal
Jobs = Callable[[], int]


def job(world: World) -> Action:
    return lambda session: matching.match_transactions(session, {"organisation_id": str(world.id)})


def dismiss(world: World, transfer: Transaction) -> Action:
    return lambda s: allocations.dismiss(s, world.id, world.owner, transfer.id)


def restore(world: World, transfer: Transaction) -> Action:
    return lambda s: allocations.restore(s, world.id, world.owner, transfer.id)


def reject(world: World, transfer: Transaction, request: PaymentRequest) -> Action:
    return lambda s: allocations.reject(s, world.id, world.owner, transfer.id, {request.id})


def cancel(world: World, request: PaymentRequest) -> Action:
    return lambda s: payment_requests.cancel_request(
        s, organisation_id=world.id, request_id=request.id, actor_id=world.owner
    )


def edit(world: World, request: PaymentRequest, amount: str) -> Action:
    return lambda s: payment_requests.update_request(
        s,
        organisation_id=world.id,
        request_id=request.id,
        changes={"amount_due": D(amount)},
        actor_id=world.owner,
    )


def close(world: World) -> Action:
    return lambda s: collections.close_collection(s, world.id, world.owner, world.collection.id)


def switch(world: World, auto_confirm: bool) -> Action:
    return lambda s: organisations.update(s, world.id, world.owner, name=None, auto_confirm=auto_confirm)


def suggestion(world: World, transfer: Transaction, request: PaymentRequest, rule: Rule = "M2") -> None:
    with get_sessionmaker().begin() as session:
        session.add(
            MatchSuggestion(
                organisation_id=world.id,
                transaction_id=transfer.id,
                request_id=request.id,
                rule=rule,
                amount=transfer.amount,
                score=90,
                reasons=[],
                engine_version="1",
            )
        )


# What may be confirmed automatically


def test_a_clean_first_payment_is_confirmed(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    request = world.request()
    transfer = world.paying(request)
    world.match()
    assert world.automatic() == {(transfer.id, request.id)}
    assert summary(world, request).status == "paid"
    settle(world, run_jobs)


def test_the_rest_after_a_different_instalment_is_confirmed(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    request = world.request("30.000")
    paid(world, world.transfer("10.000"), request, "10.000")
    transfer = world.paying(request, "20.000")
    world.match()
    assert world.automatic() == {(transfer.id, request.id)}
    settle(world, run_jobs)


def test_nothing_is_confirmed_when_the_organisation_wants_to_check_itself(
    make: Factory, run_jobs: Jobs
) -> None:
    world = World(make, auto_confirm=False)
    request = world.request()
    transfer = world.paying(request)
    world.match()
    assert world.active() == []
    assert world.suggested(transfer) == {request.id: "M1"}
    settle(world, run_jobs)


@pytest.mark.parametrize("amount", ["14.999", "15.001", "30.000"])
def test_a_wrong_amount_goes_to_review(make: Factory, run_jobs: Jobs, amount: str) -> None:
    world = World(make)
    request = world.request()
    transfer = world.paying(request, amount)
    world.match()
    assert world.active() == []
    assert world.suggested(transfer) == {request.id: "M2"}
    settle(world, run_jobs)


def test_an_undone_automatic_confirmation_is_not_confirmed_again(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    request = world.request()
    transfer = world.paying(request)
    world.match()
    run(undo(world, world.active()[0].id))
    assert set(world.suggested(transfer)) == {request.id}  # at once, before the next run
    settle(world, run_jobs)
    assert world.active() == []
    assert set(world.suggested(transfer)) == {request.id}


def test_another_transfer_after_an_undo_goes_to_review(make: Factory, run_jobs: Jobs) -> None:
    """The same bank row from another file layout looks like a new transfer."""
    world = World(make)
    request = world.request()
    first = world.paying(request)
    world.match()
    run(undo(world, world.active()[0].id))
    run(dismiss(world, first))
    again = world.paying(request)
    settle(world, run_jobs)
    assert world.active() == []
    assert set(world.suggested(again)) == {request.id}


@pytest.mark.parametrize("decision", [dismiss, None])
def test_a_transfer_a_person_turned_down_is_not_confirmed_under_a_new_identity(
    make: Factory, run_jobs: Jobs, decision: Callable[[World, Transaction], Action] | None
) -> None:
    """The bank row comes again from another file layout, after a person said it is not for this request."""
    world = World(make, auto_confirm=False)
    request = world.request()
    booked_at = datetime.now(UTC) - timedelta(days=2)
    first = world.paying(request, booked_at=booked_at)
    world.match()
    run(decision(world, first) if decision else reject(world, first, request))
    run(switch(world, True))
    again = world.paying(request, booked_at=booked_at)
    settle(world, run_jobs)
    assert world.automatic() == set()
    assert set(world.suggested(again)) == {request.id}


def test_two_equal_instalments_need_a_person(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    request = world.request("20.000")
    paid(world, world.paying(request, "10.000"), request, "10.000")
    second = world.paying(request, "10.000")
    settle(world, run_jobs)
    assert world.automatic() == set()
    assert set(world.suggested(second)) == {request.id}


def test_a_repeated_part_of_a_split_needs_a_person(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    a, b = world.request("40.000"), world.request("5.000")
    run(confirm(world, world.transfer("25.000"), (a, "15.000"), (b, "10.000")))
    again = world.paying(a, "25.000")
    settle(world, run_jobs)
    assert world.automatic() == set()
    assert set(world.suggested(again)) == {a.id}


def test_an_amount_raised_after_payment_does_not_let_the_same_row_pay_twice(
    make: Factory, run_jobs: Jobs
) -> None:
    world = World(make)
    request = world.request()
    world.paying(request)
    world.match()
    run(edit(world, request, "30.000"))
    again = world.paying(request, "15.000")
    settle(world, run_jobs)
    assert len(world.active()) == 1
    assert set(world.suggested(again)) == {request.id}


def test_new_money_after_a_refund_needs_a_person(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    request = world.request("20.000")
    paid(world, world.transfer("5.000"), request, "5.000")
    run(refund(world, request, "5.000"))
    transfer = world.paying(request, "20.000")
    settle(world, run_jobs)
    assert world.automatic() == set()
    assert set(world.suggested(transfer)) == {request.id}


def test_a_code_on_money_going_out_stops_the_automatic_confirmation(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    request, other = world.request(), world.request()
    returned, clean = world.paying(request), world.paying(other)
    code = request.reference.lower().replace("-", " ")
    world.transfer(note=f"Returned {code}", direction="out")
    world.match()
    settle(world, run_jobs)
    assert world.automatic() == {(clean.id, other.id)}
    assert set(world.suggested(returned)) == {request.id}


def test_two_transfers_with_one_code_both_go_to_review(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    request = world.request()
    transfers = [world.paying(request) for _ in range(2)]
    world.match()
    settle(world, run_jobs)
    assert world.active() == []
    assert all(set(world.suggested(t)) == {request.id} for t in transfers)


def test_a_second_transfer_with_the_code_of_a_paid_request_goes_to_review(
    make: Factory, run_jobs: Jobs
) -> None:
    world = World(make)
    request = world.request()
    first = world.paying(request)
    world.match()
    second = world.paying(request)
    settle(world, run_jobs)
    assert world.automatic() == {(first.id, request.id)}
    assert world.suggested(second) == {request.id: "M7"}


@pytest.mark.parametrize("state", ["cancelled", "closed", "draft", "overpaid"])
def test_money_for_a_request_that_is_not_open_goes_to_review(
    make: Factory, run_jobs: Jobs, state: str
) -> None:
    world = World(make)
    status = state if state in ("closed", "draft") else "open"
    request = world.request(collection=make.collection(world.organisation, status=status))
    if state == "cancelled":
        run(cancel(world, request))
    if state == "overpaid":
        paid(world, world.transfer("20.000"), request, "20.000")
    transfer = world.paying(request)
    world.match()
    settle(world, run_jobs)
    assert world.automatic() == set()
    assert world.suggested(transfer) == {request.id: "M7"}


def test_other_organisations_never_mix(make: Factory, run_jobs: Jobs) -> None:
    """The same code in two organisations: each transfer pays only its own organisation's request."""
    one, two = World(make), World(make)
    a = one.request()
    b = two.request(reference=a.reference)
    transfer = one.paying(a)
    one.match()
    two.match()
    assert one.automatic() == {(transfer.id, a.id)}
    assert two.active() == []
    assert summary(two, b).status == "unpaid"


# Someone acts between the job's snapshot and its locks


def test_two_jobs_at_once_confirm_once(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    pairs = {(world.paying(request).id, request.id) for request in [world.request() for _ in range(20)]}
    outcomes = together([job(world)] * 5)
    assert {o.name for o in outcomes} == {"ok"}
    assert world.automatic() == pairs
    assert len(world.active()) == 20
    settle(world, run_jobs)


Setup = Callable[[World, Transaction, PaymentRequest], Action]


def _outgoing(world: World, transfer: Transaction, request: PaymentRequest) -> Action:
    def add(session: Session) -> None:
        session.add(
            Transaction(
                organisation_id=world.id,
                import_id=world.statement.id,
                booked_at=datetime.now(UTC),
                amount=D("15.000"),
                direction="out",
                note=request.reference,
                fingerprint=uuid.uuid4().hex,
            )
        )
        request_matching(session, world.id)

    return add


def _rejection(world: World, transfer: Transaction, request: PaymentRequest) -> Action:
    suggestion(world, transfer, request)
    return reject(world, transfer, request)


# Each of them makes the certain match T -> R uncertain or impossible.
SETUPS: dict[str, Setup] = {
    "the transfer goes to someone else": lambda w, t, r: confirm(w, t, (w.request(), "15.000")),
    "the transfer is split": lambda w, t, r: confirm(w, t, (w.request(), "1.000")),
    "the person confirms the same pair": lambda w, t, r: confirm(w, t, (r, "15.000")),
    "another transfer pays the request": lambda w, t, r: confirm(w, w.transfer(), (r, "15.000")),
    "another transfer pays a part": lambda w, t, r: confirm(w, w.transfer(), (r, "1.000")),
    "the pair is rejected": _rejection,
    "the transfer is dismissed": lambda w, t, r: dismiss(w, t),
    "the request is cancelled": lambda w, t, r: cancel(w, r),
    "the amount is raised": lambda w, t, r: edit(w, r, "16.000"),
    "the amount is lowered": lambda w, t, r: edit(w, r, "14.000"),
    "the collection is closed": lambda w, t, r: close(w),
    "automatic confirmation is switched off": lambda w, t, r: switch(w, False),
    "money goes out with the code": _outgoing,
}


@pytest.mark.parametrize("name", SETUPS)
def test_what_a_person_does_after_the_snapshot_stops_the_confirmation(
    make: Factory, run_jobs: Jobs, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    world = World(make)
    request, untouched = world.request(), world.request()
    transfer, clean = world.paying(request), world.paying(untouched)
    after_snapshot(monkeypatch, SETUPS[name](world, transfer, request))
    world.match()
    assert (transfer.id, request.id) not in world.automatic()
    if name not in ("automatic confirmation is switched off", "the collection is closed"):
        assert (clean.id, untouched.id) in world.automatic(), "one change stops the whole run"
    settle(world, run_jobs)
    assert (transfer.id, request.id) not in world.automatic()


def test_a_return_imported_while_the_job_takes_its_locks_stops_the_confirmation(
    make: Factory, run_jobs: Jobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(make)
    request = world.request()
    transfer = world.paying(request)
    finish = under_the_jobs_locks(monkeypatch, _outgoing(world, transfer, request))
    world.match()
    assert finish().name == "ok"
    assert world.automatic() == set()
    settle(world, run_jobs)
    assert set(world.suggested(transfer)) == {request.id}


def test_a_transfer_restored_after_the_snapshot_is_seen_by_the_next_run(
    make: Factory, run_jobs: Jobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(make)
    request = world.request()
    transfer = world.paying(request)
    run(dismiss(world, transfer))
    run_jobs()
    after_snapshot(monkeypatch, restore(world, transfer))
    world.match()
    assert world.active() == []
    settle(world, run_jobs)
    assert world.automatic() == {(transfer.id, request.id)}


@pytest.mark.parametrize("name", sorted(set(SETUPS) - {"money goes out with the code"}))
def test_the_job_waits_for_a_person_who_is_about_to_save(make: Factory, run_jobs: Jobs, name: str) -> None:
    """The person holds the locks first. The one left out takes no lock that the job needs, so the job may win."""
    world = World(make)
    request = world.request()
    transfer = world.paying(request)
    person, matcher = overlap(SETUPS[name](world, transfer, request), job(world))
    assert (person.name, matcher.name) == ("ok", "ok")
    assert (transfer.id, request.id) not in world.automatic()
    settle(world, run_jobs)
    assert (transfer.id, request.id) not in world.automatic()


@pytest.mark.parametrize("name", sorted(set(SETUPS) - {"the pair is rejected"}))
def test_a_person_who_comes_after_the_job_gets_a_clear_answer(
    make: Factory, run_jobs: Jobs, name: str
) -> None:
    world = World(make)
    request = world.request()
    transfer = world.paying(request)
    matcher, person = overlap(job(world), SETUPS[name](world, transfer, request))
    assert matcher.name == "ok"
    expected = {
        "the transfer goes to someone else": "already_allocated",
        "the transfer is split": "already_allocated",
        "the person confirms the same pair": "already_allocated",
        "the transfer is dismissed": "already_allocated",
    }
    assert person.name == expected.get(name, "ok")
    assert (transfer.id, request.id) in world.automatic()
    settle(world, run_jobs)


def test_rejecting_a_pair_that_was_just_confirmed_does_not_look_like_a_success(make: Factory) -> None:
    """Otherwise the person has said no, and the money stays confirmed for exactly this request."""
    world = World(make)
    request = world.request()
    transfer = world.paying(request)
    suggestion(world, transfer, request)
    matcher, person = overlap(job(world), reject(world, transfer, request))
    assert matcher.name == "ok"
    assert (transfer.id, request.id) in world.automatic()
    assert_money_is_sound(world.id)
    assert person.name == "already_allocated"


def test_people_split_in_every_order_while_the_job_confirms(make: Factory, run_jobs: Jobs) -> None:
    world = World(make)
    requests = [world.request() for _ in range(20)]
    transfers = [world.paying(request) for request in requests]
    actions = [job(world)] * 3
    actions += [
        confirm(world, transfers[i], (requests[-i - 1], "5.000"), (requests[i], "5.000")) for i in range(20)
    ]
    outcomes = together(actions)
    assert {o.name for o in outcomes} <= {"ok", "already_allocated"}
    settle(world, run_jobs)


# The queue


def waiting_jobs() -> int:
    with get_sessionmaker()() as session:
        return (
            session.scalar(
                select(func.count()).select_from(Job).where(Job.type == MATCH_JOB, Job.status == "queued")
            )
            or 0
        )


def test_many_changes_wait_for_one_run(make: Factory) -> None:
    world = World(make)
    for _ in range(5):
        run(edit(world, world.request(), "16.000"))
    assert waiting_jobs() == 1


def test_a_new_setting_or_date_is_followed_by_a_matching_run(make: Factory, run_jobs: Jobs) -> None:
    world = World(make, auto_confirm=False)
    request = world.request()
    transfer = world.paying(request)
    price = collections.PriceOptionInput(label="Fee", amount=D("15.000"))

    def save(closes_at: datetime | None, title: str) -> None:
        def update(session: Session) -> None:
            nonlocal price
            data = collections.CollectionInput(
                title=title, cliq_alias="EXAMPLE", closes_at=closes_at, price_options=[price]
            )
            view = collections.update_collection(session, world.id, world.owner, world.collection.id, data)
            [option] = view.price_options
            price = collections.PriceOptionInput(id=option.id, label=option.label, amount=option.amount)

        run(update)

    save(None, "Workshop")
    run_jobs()
    assert world.suggested(transfer) == {request.id: "M1"}
    save(None, "Another title")
    assert waiting_jobs() == 0
    save(datetime.now(UTC) + timedelta(days=9), "Another title")
    assert waiting_jobs() == 1
    run_jobs()
    run(close(world))
    settle(world, run_jobs)
    assert world.suggested(transfer) == {request.id: "M7"}
    run(lambda s: collections.open_collection(s, world.id, world.owner, world.collection.id))
    run_jobs()
    run(switch(world, True))
    settle(world, run_jobs)
    assert world.automatic() == {(transfer.id, request.id)}


def test_a_change_saved_while_the_job_is_being_taken_is_seen_by_a_later_run(
    make: Factory, run_jobs: Jobs
) -> None:
    world = World(make)
    request = world.request("16.000")
    transfer = world.paying(request, "15.000")
    run(edit(world, request, "17.000"))
    # The edit is saved but not committed, and it relies on the waiting job. The worker must leave that job alone.
    person, worker = overlap(edit(world, request, "15.000"), lambda s: run_next_job())
    assert (person.name, worker.name, worker.value) == ("ok", "ok", False)
    settle(world, run_jobs)
    assert world.automatic() == {(transfer.id, request.id)}


def test_a_worker_that_dies_during_a_run_leaves_nothing_and_the_next_one_confirms_once(
    make: Factory, run_jobs: Jobs, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(make)
    pairs = {(world.paying(request).id, request.id) for request in [world.request() for _ in range(3)]}
    request_matching(db, world.id)
    db.commit()
    real, calls = audit.event_hash, 0

    def dies(event: AuditEvent) -> str:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("power cut")
        return real(event)

    monkeypatch.setattr(audit, "event_hash", dies)
    assert run_next_job()
    assert world.active() == []
    monkeypatch.setattr(audit, "event_hash", real)
    db.execute(Job.__table__.update().values(run_after=func.now()))  # type: ignore[attr-defined]
    db.commit()
    settle(world, run_jobs)
    assert world.automatic() == pairs


def test_a_job_for_a_deleted_organisation_ends_quietly(db: Session) -> None:
    run_matching(uuid.uuid4())


def test_more_than_a_thousand_confirmations_take_several_runs_and_miss_nothing(
    make: Factory, db: Session, run_jobs: Jobs, record_property: Callable[[str, object], None]
) -> None:
    world = World(make)
    requests = [world_request(world) for _ in range(1050)]
    transfers = [world_transfer(world, request) for request in requests]
    db.add_all(requests)
    db.flush()
    db.add_all(transfers)
    request_matching(db, world.id)
    db.commit()

    started = time.perf_counter()
    assert run_next_job()
    seconds = time.perf_counter() - started
    record_property("seconds for 1,000 automatic confirmations", round(seconds, 1))
    assert len(world.active()) == matching.MAX_CONFIRMATIONS == 1000
    settle(world, run_jobs)
    assert world.automatic() == {(t.id, r.id) for t, r in zip(transfers, requests, strict=True)}
    # People wait for the locks of the whole batch, and the lease of the job is 60 s.
    assert seconds < 20


def world_request(world: World) -> PaymentRequest:
    from app.matching.reference import new_code

    return PaymentRequest(
        id=uuid.uuid4(),
        organisation_id=world.id,
        collection_id=world.collection.id,
        payer_name="Example Payer",
        amount_due=D("15.000"),
        reference=new_code(),
        page_token_hash=uuid.uuid4().hex,
    )


def world_transfer(world: World, request: PaymentRequest) -> Transaction:
    return Transaction(
        id=uuid.uuid4(),
        organisation_id=world.id,
        import_id=world.statement.id,
        booked_at=datetime.now(UTC),
        amount=D("15.000"),
        direction="in",
        note=request.reference,
        fingerprint=uuid.uuid4().hex,
    )


def test_an_organisation_deleted_during_a_run_leaves_no_error_behind(
    make: Factory, db: Session, run_jobs: Jobs
) -> None:
    world = World(make)
    world.paying(world.request())
    name = world.organisation.name
    matcher, owner = overlap(
        job(world), lambda s: organisations.delete_organisation(s, world.id, world.owner, name)
    )
    assert (matcher.name, owner.name) == ("ok", "ok")
    assert db.scalar(select(func.count()).select_from(Organisation)) == 0
    assert_no_rows_left(db)


def assert_no_rows_left(db: Session) -> None:
    for model in (Transaction, PaymentRequest, MatchSuggestion):
        assert db.scalar(select(func.count()).select_from(model)) == 0


def test_deleting_the_organisation_while_the_job_wants_to_save(
    make: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleting locks the organisation and then its transfers. The job locks transfers, then refers to the
    organisation. If the two wait for each other, PostgreSQL ends one of them with an error."""
    world = World(make)
    world.paying(world.request())
    name = world.organisation.name
    finish = under_the_jobs_locks(
        monkeypatch, lambda s: organisations.delete_organisation(s, world.id, world.owner, name)
    )
    [matcher] = together([job(world)])
    assert (finish().name, matcher.name) == ("ok", "ok")


def upload_one_row(world: World) -> dict[str, Any]:
    """A started import, and what its job gets."""
    content = b"Date,Description,Sender,Amount,Reference\n2026-12-01,Fee,Example Payer,15.000,REF-1"
    with get_sessionmaker()() as session:
        upload = imports.upload(session, world.id, world.owner, content)
        assert upload.mapping
        imports.start(session, world.id, world.owner, upload.statement.id, upload.mapping, None)
    return {"organisation_id": str(world.id), "import_id": str(upload.statement.id)}


def test_deleting_the_organisation_while_an_import_runs(
    make: Factory, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The import has its row when the owner deletes the organisation, and only then saves the transfers."""
    world = World(make)
    name, payload = world.organisation.name, upload_one_row(world)
    finish = after_step(
        monkeypatch,
        imports,
        "read_statement",
        read_statement,
        lambda s: organisations.delete_organisation(s, world.id, world.owner, name),
    )
    [importer] = together([lambda s: imports.run_import(s, payload)])
    assert (finish().name, importer.name) == ("ok", "ok")
    assert_no_rows_left(db)


def test_an_import_whose_organisation_is_being_deleted_ends_quietly(make: Factory, db: Session) -> None:
    world = World(make)
    name, payload = world.organisation.name, upload_one_row(world)
    owner, importer = overlap(
        lambda s: organisations.delete_organisation(s, world.id, world.owner, name),
        lambda s: imports.run_import(s, payload),
    )
    assert (owner.name, importer.name) == ("ok", "ok")
    assert_no_rows_left(db)


def test_the_invariants_hold_after_a_long_random_session(make: Factory, run_jobs: Jobs) -> None:
    import random

    world = World(make)
    rng = random.Random(7)
    requests = [world.request(rng.choice(["10.000", "15.000"])) for _ in range(12)]
    transfers = [
        world.paying(rng.choice(requests), rng.choice(["10.000", "15.000", "25.000"])) for _ in range(20)
    ]
    for _ in range(4):
        actions: list[Action] = [job(world), job(world)]
        actions += [undo(world, a.id) for a in rng.sample(world.active(), min(4, len(world.active())))]
        for _ in range(6):
            t, r = rng.choice(transfers), rng.choice(requests)
            actions += [
                rng.choice(
                    [
                        confirm(world, t, (r, "10.000")),
                        dismiss(world, t),
                        restore(world, t),
                        refund(world, r, "5.000"),
                        edit(world, r, rng.choice(["10.000", "15.000", "20.000"])),
                    ]
                )
            ]
        rng.shuffle(actions)
        for outcome in together(actions):
            assert " " not in outcome.name, outcome.name  # a database error, not an answer
        assert_money_is_sound(world.id)
    settle(world, run_jobs)
