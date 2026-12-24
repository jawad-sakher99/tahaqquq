"""Sample data and the nightly reset of the public demo."""

import uuid
from collections import Counter
from collections.abc import Callable

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.jobs.worker import run_next_job
from app.models import (
    Allocation,
    Base,
    Collection,
    Job,
    MatchSuggestion,
    Organisation,
    PaymentRequest,
    StatementImport,
    Transaction,
    User,
)
from app.services import allocations, demo, imports, matching
from app.services.audit import verify_chain
from app.services.sample_data import create_sample_data
from tests.factories import Factory
from tests.integration.money_checks import (
    Action,
    World,
    assert_money_is_sound,
    overlap,
    together,
    under_the_jobs_locks,
)
from tests.integration.test_money_allocations import paid, run

Jobs = Callable[[], int]


def count(db: Session, model: type[Base]) -> int:
    db.rollback()
    return db.scalar(select(func.count()).select_from(model)) or 0


def everything_of(organisation_id: uuid.UUID) -> list[str]:
    """Every row of one organisation in every table."""
    with get_sessionmaker()() as session:
        return [
            f"{table.name} {row}"
            for table in Base.metadata.sorted_tables
            if "organisation_id" in table.c
            for row in sorted(
                map(
                    str,
                    session.execute(select(table).where(table.c.organisation_id == organisation_id)).all(),
                )
            )
        ]


def assert_expected_matching(db: Session, organisation_id: uuid.UUID) -> None:
    """Two automatic, one by name, one wrong amount, one split for two payers, one unmatched, one outgoing."""
    db.rollback()
    rows = {
        t.bank_reference: t
        for t in db.scalars(select(Transaction).where(Transaction.organisation_id == organisation_id))
    }
    assert set(rows) == {f"SAMPLE-100{n}" for n in range(1, 8)}
    names = {
        r.id: r.payer_name
        for r in db.scalars(select(PaymentRequest).where(PaymentRequest.organisation_id == organisation_id))
    }
    assert len(names) == 12
    given = {
        (a.transaction_id, names[a.request_id], a.source, str(a.amount))
        for a in db.scalars(select(Allocation).where(Allocation.organisation_id == organisation_id))
    }
    assert given == {
        (rows["SAMPLE-1001"].id, "Lina Testwell", "auto", "15.000"),
        (rows["SAMPLE-1002"].id, "سلمى تجريبي", "auto", "15.000"),
    }
    open_suggestions = {
        (s.transaction_id, names[s.request_id], s.rule, str(s.amount))
        for s in db.scalars(
            select(MatchSuggestion).where(
                MatchSuggestion.organisation_id == organisation_id, MatchSuggestion.status == "open"
            )
        )
    }
    assert open_suggestions == {
        (rows["SAMPLE-1003"].id, "Adam Sampleton", "M5", "25.000"),
        (rows["SAMPLE-1004"].id, "كريم نموذجي", "M2", "20.000"),
        (rows["SAMPLE-1005"].id, "Maya Placeholder", "M3", "15.000"),
        (rows["SAMPLE-1005"].id, "Rami Placeholder", "M3", "15.000"),
    }
    assert rows["SAMPLE-1007"].direction == "out"
    assert_money_is_sound(organisation_id)


# Sample data


def test_two_calls_at_once_create_the_sample_data_once(make: Factory, db: Session, run_jobs: Jobs) -> None:
    organisation = make.organisation()
    owner = make.member(organisation)
    outcomes = together([lambda s: create_sample_data(s, organisation.id, owner.id)] * 5)
    assert Counter(o.name for o in outcomes) == {"ok": 1, "organisation_not_empty": 4}
    assert (count(db, Collection), count(db, StatementImport)) == (1, 1)
    run_jobs()
    assert_expected_matching(db, organisation.id)


def test_sample_data_that_fails_at_the_last_step_leaves_nothing(
    make: Factory, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    organisation = make.organisation()
    owner = make.member(organisation)
    before = everything_of(organisation.id)
    real = imports.start

    def fails(*args: object) -> None:
        real(*args)  # type: ignore[arg-type]
        raise RuntimeError("power cut")

    monkeypatch.setattr(imports, "start", fails)
    [outcome] = together([lambda s: create_sample_data(s, organisation.id, owner.id)])
    assert outcome.name == "RuntimeError('power cut')"
    assert everything_of(organisation.id) == before
    assert count(db, Job) == 0
    monkeypatch.undo()
    [again] = together([lambda s: create_sample_data(s, organisation.id, owner.id)])
    assert again.name == "ok"


@pytest.mark.parametrize("existing", ["collection", "transaction"])
def test_sample_data_never_mixes_with_real_data(make: Factory, existing: str) -> None:
    organisation = make.organisation()
    owner = make.member(organisation)
    if existing == "collection":
        make.collection(organisation)
    else:
        make.transaction(make.statement(organisation))
    before = everything_of(organisation.id)
    [outcome] = together([lambda s: create_sample_data(s, organisation.id, owner.id)])
    assert outcome.name == "organisation_not_empty"
    assert everything_of(organisation.id) == before


# The demo reset


@pytest.fixture
def demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "demo_mode", True)


def reset(db: Session) -> None:
    """Midnight: the waiting reset is due now, and the worker runs it."""
    with get_sessionmaker().begin() as session:
        demo.schedule_reset(session)
        session.execute(update(Job).where(Job.type == demo.RESET_JOB).values(run_after=func.now()))
    while run_next_job():
        pass
    db.rollback()


def resets_waiting(db: Session) -> int:
    db.rollback()
    return len(db.scalars(select(Job).where(Job.type == demo.RESET_JOB, Job.status == "queued")).all())


def a_waiting_transfer(db: Session) -> tuple[uuid.UUID, uuid.UUID]:
    row = db.execute(
        select(MatchSuggestion.transaction_id, MatchSuggestion.request_id).where(
            MatchSuggestion.organisation_id == demo.ORGANISATION_ID, MatchSuggestion.rule == "M2"
        )
    ).one()
    return row.transaction_id, row.request_id


def visitor_confirms(db: Session) -> Action:
    from decimal import Decimal

    transfer, request = a_waiting_transfer(db)
    return lambda s: allocations.confirm(
        s, demo.ORGANISATION_ID, demo.USER_ID, transfer, [(request, Decimal("20.000"))]
    )


def test_the_reset_does_nothing_when_demo_mode_is_off(make: Factory, db: Session) -> None:
    assert not get_settings().demo_mode
    # Even if an organisation with this very id exists.
    db.add(Organisation(id=demo.ORGANISATION_ID, name="Real club"))
    db.add(Job(type=demo.RESET_JOB, payload={}))
    db.commit()
    assert run_next_job()
    assert not run_next_job()
    db.expire_all()
    assert db.get_one(Organisation, demo.ORGANISATION_ID).name == "Real club"
    assert (count(db, Organisation), count(db, User), resets_waiting(db)) == (1, 0, 0)
    with get_sessionmaker().begin() as session:
        demo.schedule_reset(session)
    assert resets_waiting(db) == 0


@pytest.mark.usefixtures("demo_mode")
def test_the_reset_rebuilds_the_demo_and_touches_nobody_else(make: Factory, db: Session) -> None:
    neighbour = World(make)
    request = neighbour.request()
    paid(neighbour, neighbour.transfer(), request, "15.000")
    neighbour.paying(neighbour.request())
    neighbour.match()
    before = everything_of(neighbour.id)

    reset(db)
    assert_expected_matching(db, demo.ORGANISATION_ID)
    first = set(db.scalars(select(PaymentRequest.id)))
    run(visitor_confirms(db))
    assert count(db, Allocation) == 5

    reset(db)
    assert_expected_matching(db, demo.ORGANISATION_ID)
    demo_requests = set(
        db.scalars(select(PaymentRequest.id).where(PaymentRequest.organisation_id == demo.ORGANISATION_ID))
    )
    assert not demo_requests & first, "the old payers are still there"
    assert count(db, Organisation) == 2
    assert resets_waiting(db) == 1
    assert verify_chain(db, demo.ORGANISATION_ID).intact
    assert everything_of(neighbour.id) == before
    assert db.scalar(text("SELECT count(*) FROM jobs WHERE status = 'dead' OR last_error IS NOT NULL")) == 0


@pytest.mark.usefixtures("demo_mode")
@pytest.mark.parametrize("visitor_first", [True, False])
def test_the_reset_meets_a_visitor_who_confirms(make: Factory, db: Session, visitor_first: bool) -> None:
    reset(db)
    actions: list[Action] = [visitor_confirms(db), lambda s: demo.reset_demo(s, {})]
    first, second = overlap(*(actions if visitor_first else reversed(actions)))
    assert (first.name, second.name) == ("ok", "ok" if visitor_first else "not_found")
    while run_next_job():
        pass
    assert_expected_matching(db, demo.ORGANISATION_ID)


@pytest.mark.usefixtures("demo_mode")
def test_the_reset_meets_the_matching_job(
    make: Factory, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PostgreSQL may end one of the two. The worker then tries it again, and the demo must be whole."""
    reset(db)
    # One certain match, so that the job saves something.
    request = db.scalars(select(PaymentRequest).where(PaymentRequest.payer_name == "Sami Exampleson")).one()
    statement = db.scalars(select(StatementImport)).one()
    make.transaction(statement, "15.000", note=request.reference)
    finish = under_the_jobs_locks(monkeypatch, lambda s: demo.reset_demo(s, {}))
    payload = {"organisation_id": str(demo.ORGANISATION_ID)}
    [matcher] = together([lambda s: matching.match_transactions(s, payload)])
    assert {finish().name, matcher.name} <= {"ok", "OperationalError 40P01"}
    monkeypatch.undo()
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    reset(db)
    assert_expected_matching(db, demo.ORGANISATION_ID)
