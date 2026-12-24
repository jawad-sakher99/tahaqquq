"""What must be true about money after every test, and tools to force the order of two database transactions."""

import threading
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.core.money import format_money
from app.matching import engine
from app.models import (
    Allocation,
    AuditEvent,
    Collection,
    MatchSuggestion,
    Organisation,
    PaymentRequest,
    RefundRecord,
    StatementImport,
    Transaction,
)
from app.services import allocations, matching
from app.services.audit import verify_chain
from tests.factories import Factory

Action = Callable[[Session], object]
TIMEOUT = 20


class World:
    """An organisation with its owner, one open collection and one statement."""

    def __init__(self, make: Factory, *, auto_confirm: bool = True) -> None:
        self.make = make
        self.organisation: Organisation = make.organisation(auto_confirm=auto_confirm)
        self.id = self.organisation.id
        self.owner = make.member(self.organisation).id
        self.collection: Collection = make.collection(self.organisation)
        self.statement: StatementImport = make.statement(self.organisation)

    def request(self, amount: str = "15.000", **values: Any) -> PaymentRequest:
        return self.make.request(values.pop("collection", self.collection), amount, **values)

    def transfer(self, amount: str = "15.000", note: str = "", **values: Any) -> Transaction:
        return self.make.transaction(self.statement, amount, note=note, **values)

    def paying(self, request: PaymentRequest, amount: str | None = None, **values: Any) -> Transaction:
        return self.transfer(amount or str(request.amount_due), f"Fee {request.reference}", **values)

    def match(self) -> None:
        run_matching(self.id)

    def active(self) -> list[Allocation]:
        with get_sessionmaker()() as session:
            return list(
                session.scalars(
                    select(Allocation).where(
                        Allocation.organisation_id == self.id, Allocation.reversed_at.is_(None)
                    )
                )
            )

    def automatic(self) -> set[tuple[uuid.UUID, uuid.UUID]]:
        """Active automatic confirmations as (transfer, request)."""
        return {(a.transaction_id, a.request_id) for a in self.active() if a.source == "auto"}

    def suggested(self, transfer: Transaction) -> dict[uuid.UUID, str]:
        """Open suggestions of a transfer: request and rule."""
        with get_sessionmaker()() as session:
            rows = session.execute(
                select(MatchSuggestion.request_id, MatchSuggestion.rule).where(
                    MatchSuggestion.transaction_id == transfer.id, MatchSuggestion.status == "open"
                )
            )
            return {row.request_id: row.rule for row in rows}


def run_matching(organisation_id: uuid.UUID) -> None:
    with get_sessionmaker().begin() as session:
        matching.match_transactions(session, {"organisation_id": str(organisation_id)})


def assert_money_is_sound(organisation_id: uuid.UUID) -> None:
    """The global invariants, calculated here from plain rows without any query of the application."""
    with get_sessionmaker()() as session:

        def rows[Row](model: type[Row]) -> Sequence[Row]:
            return session.scalars(
                select(model).where(model.organisation_id == organisation_id)  # type: ignore[attr-defined]
            ).all()

        transactions = {t.id: t for t in rows(Transaction)}
        requests = {r.id: r for r in rows(PaymentRequest)}
        allocations = rows(Allocation)
        refunds = rows(RefundRecord)
        log = sorted(rows(AuditEvent), key=lambda e: e.position)
        # The demo organisation is deleted and made again under one id. Its log stays, its rows are new.
        begin = max((i for i, e in enumerate(log) if e.action == "organisation.deleted"), default=-1) + 1
        events = log[begin:]

        given: defaultdict[uuid.UUID, Decimal] = defaultdict(Decimal)
        paid: defaultdict[uuid.UUID, Decimal] = defaultdict(Decimal)
        for allocation in allocations:
            assert transactions[allocation.transaction_id].direction == "in"
            assert allocation.request_id in requests, "an allocation crosses organisations"
            assert (allocation.source == "auto") == (allocation.created_by is None)
            if allocation.reversed_at is None:
                given[allocation.transaction_id] += allocation.amount
                paid[allocation.request_id] += allocation.amount
        for transaction_id, amount in given.items():
            assert amount <= transactions[transaction_id].amount, "money is counted twice"
        returned: defaultdict[uuid.UUID, Decimal] = defaultdict(Decimal)
        for refund in refunds:
            returned[refund.request_id] += refund.amount
        for request_id, amount in returned.items():
            assert amount <= paid[request_id], "more was refunded than paid"

        expected: Counter[tuple[str, uuid.UUID, str]] = Counter()
        for allocation in allocations:
            amount_text = format_money(allocation.amount)
            expected["allocation.created", allocation.id, amount_text] += 1
            if allocation.reversed_at is not None:
                expected["allocation.reversed", allocation.id, amount_text] += 1
        for refund in refunds:
            expected["refund.recorded", refund.id, format_money(refund.amount)] += 1
        recorded = Counter(
            (e.action, e.target_id, (e.after or {}).get("amount"))
            for e in events
            if e.action in ("allocation.created", "allocation.reversed", "refund.recorded")
        )
        assert recorded == expected, "a change and its audit event do not agree"
        dismissals: Counter[uuid.UUID | None] = Counter()
        for e in events:
            if e.action in ("transaction.dismissed", "transaction.restored"):
                dismissals[e.target_id] += 1 if e.action == "transaction.dismissed" else -1
        for transaction in transactions.values():
            assert dismissals[transaction.id] == (transaction.dismissed_at is not None)

        if log:
            report = verify_chain(session, organisation_id)
            assert report.intact, report
            assert report.checked == len(log)


@dataclass
class Outcome:
    value: object = None
    error: BaseException | None = None

    @property
    def name(self) -> str:
        """`ok`, the code of an expected error, or what went wrong."""
        if self.error is None:
            return "ok"
        if isinstance(self.error, AppError):
            return self.error.code
        if isinstance(self.error, DBAPIError) and isinstance(self.error.orig, psycopg.Error):
            return f"{type(self.error).__name__} {self.error.orig.sqlstate}"
        return repr(self.error)


def _start(work: Callable[[], object], outcome: Outcome) -> threading.Thread:
    def run() -> None:
        try:
            outcome.value = work()
        except BaseException as error:
            outcome.error = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def _join(threads: Sequence[threading.Thread]) -> None:
    deadline = time.monotonic() + TIMEOUT
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    assert not any(thread.is_alive() for thread in threads), "a thread hangs"


def _in_session(action: Action) -> object:
    with get_sessionmaker()() as session:
        value = action(session)
        session.commit()
        return value


def together(actions: Sequence[Action]) -> list[Outcome]:
    """Starts every action at the same moment, each in its own thread and session."""
    barrier = threading.Barrier(len(actions), timeout=TIMEOUT)
    outcomes = [Outcome() for _ in actions]

    def work(action: Action) -> Callable[[], object]:
        def run() -> object:
            barrier.wait()
            return _in_session(action)

        return run

    _join([_start(work(action), outcome) for action, outcome in zip(actions, outcomes, strict=True)])
    return outcomes


def overlap(first: Action, second: Action) -> tuple[Outcome, Outcome]:
    """`first` has done everything except its commit when `second` starts. It commits as soon as `second` waits
    for one of its locks, or has finished without waiting."""
    reached, go = threading.Event(), threading.Event()
    outcomes = Outcome(), Outcome()

    def slow() -> object:
        with get_sessionmaker()() as session:

            @event.listens_for(session, "before_commit")
            def pause(_: Session) -> None:
                if not reached.is_set():
                    reached.set()
                    go.wait(TIMEOUT)

            value = first(session)
            session.commit()
            return value

    threads = [_start(slow, outcomes[0])]
    try:
        while not reached.wait(0.01) and threads[0].is_alive():
            pass
        threads.append(_start(lambda: _in_session(second), outcomes[1]))
        deadline = time.monotonic() + 5
        while threads[1].is_alive() and not _someone_waits():
            assert time.monotonic() < deadline, "the second action neither waits nor ends"
            time.sleep(0.01)
    finally:
        go.set()
        _join(threads)
    return outcomes


def _someone_waits() -> bool:
    with get_sessionmaker()() as session:
        return bool(
            session.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
        )


def after_snapshot(monkeypatch: pytest.MonkeyPatch, action: Action) -> None:
    """The next matching run reads its snapshot, then `action` commits, then the run takes its locks."""
    real = engine.match
    waiting = [action]

    def match(*args: Any) -> list[engine.Decision]:
        decisions = real(*args)
        if waiting:
            _in_session(waiting.pop())
        return decisions

    monkeypatch.setattr(engine, "match", match)


def under_the_jobs_locks(monkeypatch: pytest.MonkeyPatch, action: Action) -> Callable[[], Outcome]:
    """The next matching run locks its rows, then `action` starts and waits for one of them, then the run saves."""
    return after_step(monkeypatch, matching, "lock_requests", allocations.lock_requests, action)


def after_step(
    monkeypatch: pytest.MonkeyPatch, module: object, name: str, real: Callable[..., Any], action: Action
) -> Callable[[], Outcome]:
    """The next call of `real`, which `module` knows as `name`, starts `action` and returns once that waits or ends.

    Call the result afterwards to get the outcome of the action.
    """
    outcome = Outcome()
    threads: list[threading.Thread] = []

    def step(*args: Any) -> Any:
        value = real(*args)
        if not threads:
            threads.append(_start(lambda: _in_session(action), outcome))
            while threads[0].is_alive() and not _someone_waits():
                time.sleep(0.01)
        return value

    monkeypatch.setattr(module, name, step)

    def finish() -> Outcome:
        assert threads, "the step never ran"
        _join(threads)
        return outcome

    return finish


def settle(world: World, run_jobs: Callable[[], int]) -> None:
    """Runs what is queued. After that, one more matching run must change nothing."""

    def state() -> list[Any]:
        with get_sessionmaker()() as session:
            return [
                sorted(map(str, session.execute(text(f"SELECT * FROM {table}")).all()))
                for table in ("allocations", "match_suggestions", "audit_events")
            ]

    run_jobs()
    assert_money_is_sound(world.id)
    before = state()
    world.match()
    assert state() == before, "matching has not come to rest"
