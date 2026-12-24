"""The job that runs the matching engine for one organisation and saves its decisions.

The engine works on a snapshot without row locks, so people can keep reviewing meanwhile. Before anything is saved,
the affected rows are locked and read again. Whatever changed since the snapshot is left for the next run.
"""

import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import (
    ARRAY,
    ColumnElement,
    Uuid,
    any_,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    true,
    union_all,
    update,
)
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.metrics import count_match
from app.jobs.queue import handler
from app.matching import engine
from app.matching.reference import find_codes
from app.models import (
    Allocation,
    Collection,
    MatchSuggestion,
    Organisation,
    PaymentRequest,
    Transaction,
)
from app.services.allocations import (
    MATCH_JOB,
    add_allocations,
    allocated_amount,
    lock_collections,
    lock_requests,
    request_matching,
)
from app.services.live import publish_change
from app.services.status import ZERO, balances

logger = logging.getLogger(__name__)

# The audit chain is locked while confirmations are saved, so one run saves a limited number and queues the next run.
MAX_CONFIRMATIONS = 1000


@dataclass(frozen=True)
class _OpenTransaction:
    facts: engine.Transaction  # its amount is what is left to allocate
    # A person split or undid it before, so a person decides about it from now on.
    touched: bool
    # Rejected requests, and those that already got a part of it.
    excluded: frozenset[uuid.UUID]


@dataclass(frozen=True)
class _Request:
    facts: engine.Request
    # Money went back, the same amount came before, or a person turned such a transfer down: new money may be a
    # mistake, or one transfer imported twice.
    needs_person: bool


@dataclass(frozen=True)
class _Suggestion:
    rule: str
    amount: Decimal
    score: int
    reasons: list[dict[str, Any]]


@handler(MATCH_JOB)
def match_transactions(session: Session, payload: dict[str, Any]) -> None:
    organisation_id = uuid.UUID(payload["organisation_id"])
    # One run at a time per organisation, and the second one sees everything the first one saved.
    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"matching:{organisation_id}", 0)))
    )
    auto_confirm = _auto_confirm(session, organisation_id)
    if auto_confirm is None:
        return  # the organisation was deleted

    transactions = _open_transactions(session, organisation_id)
    requests = _requests(session, organisation_id)
    decisions = engine.match(
        [transaction.facts for transaction in transactions.values()],
        [request.facts for request in requests.values()],
        engine.Config(
            auto_confirm=auto_confirm,
            rejected_pairs=frozenset(
                (transaction_id, request_id)
                for transaction_id, transaction in transactions.items()
                for request_id in transaction.excluded
            ),
        ),
    )

    confirmations: dict[uuid.UUID, tuple[uuid.UUID, _Suggestion]] = {}
    postponed: set[uuid.UUID] = set()
    wanted: dict[uuid.UUID, dict[uuid.UUID, _Suggestion]] = {}
    for decision in decisions:
        if decision.outcome == "unmatched":
            continue
        suggestions = {
            c.request_id: _Suggestion(decision.rule, c.amount, c.score, list(c.reasons))
            for c in decision.candidates
        }
        if decision.outcome == "confirm" and _is_certain(
            transactions[decision.transaction_id], requests, suggestions
        ):
            if len(confirmations) < MAX_CONFIRMATIONS:
                confirmations[decision.transaction_id] = next(iter(suggestions.items()))
            else:
                postponed.add(decision.transaction_id)
        else:
            wanted[decision.transaction_id] = suggestions

    saved = _open_suggestions(session, organisation_id)
    changed = {
        transaction_id
        for transaction_id in (saved.keys() | wanted.keys()) - confirmations.keys() - postponed
        if {request_id: s for request_id, (_, s) in saved.get(transaction_id, {}).items()}
        != wanted.get(transaction_id, {})
    }
    affected = changed | confirmations.keys()
    if not affected:
        return

    # Before the transactions, like everyone else. From here nobody can switch automatic confirmation off, close one
    # of these collections or delete the organisation until this run has saved.
    still_automatic = _auto_confirm(session, organisation_id, lock=True)
    if still_automatic is None:
        return
    paid_requests = {request_id for request_id, _ in confirmations.values()}
    lock_collections(session, organisation_id, paid_requests)
    session.execute(
        select(Transaction.id)
        .where(Transaction.organisation_id == organisation_id, _in(Transaction.id, affected))
        .order_by(Transaction.id)
        .with_for_update()
    )
    now_open = _open_transactions(session, organisation_id, affected)
    unchanged = {t for t in affected if now_open.get(t) == transactions.get(t)}

    lock_requests(session, organisation_id, paid_requests)
    now_requests = _requests(session, organisation_id, paid_requests)
    confirmed: dict[uuid.UUID, tuple[uuid.UUID, _Suggestion]] = {}
    for transaction_id, (request_id, suggestion) in confirmations.items():
        # Popped, so a second transaction for the same request in this run is not confirmed on the old balance.
        request = now_requests.pop(request_id, None)
        if (
            still_automatic
            and transaction_id in unchanged
            and request is not None
            and request == requests[request_id]
        ):
            confirmed[transaction_id] = (request_id, suggestion)

    _save_suggestions(session, organisation_id, (changed & unchanged) | confirmed.keys(), wanted, confirmed)
    if confirmed:
        shares = [(t, request_id, suggestion.amount) for t, (request_id, suggestion) in confirmed.items()]
        # This also queues the next run: the requests paid here may be suggested for other transactions.
        add_allocations(session, organisation_id, None, shares)
    elif len(unchanged) < len(affected) or confirmations:
        request_matching(session, organisation_id)
    for _, suggestion in confirmed.values():
        count_match(suggestion.rule, "confirm")
    for transaction_id in changed & unchanged:
        for rule in {suggestion.rule for suggestion in wanted.get(transaction_id, {}).values()}:
            count_match(rule, "review")
    # Confirmations announce themselves through the audit log. New suggestions alone would not be seen.
    publish_change(session, organisation_id)
    logger.info(
        "matching done",
        extra={
            "organisation_id": str(organisation_id),
            "open_transactions": len(transactions),
            "confirmed": len(confirmed),
            "suggestions_changed": len(changed & unchanged),
        },
    )


def _is_certain(
    transaction: _OpenTransaction,
    requests: dict[uuid.UUID, _Request],
    suggestions: dict[uuid.UUID, _Suggestion],
) -> bool:
    """Checks the engine's answer once more and adds what the engine cannot know. Anything else goes to a person."""
    if len(suggestions) != 1 or transaction.touched:
        return False
    ((request_id, suggestion),) = suggestions.items()
    request = requests[request_id]
    return (
        not request.needs_person
        and request.facts.state == "open"
        and request.facts.due == suggestion.amount == transaction.facts.amount
    )


def _set_aside_codes(
    session: Session, organisation_id: uuid.UUID
) -> tuple[set[str], set[tuple[str, Decimal]]]:
    """Codes on money going out, which was sent back or refunded, and codes with the amount of dismissed transfers."""
    rows = session.execute(
        select(Transaction.direction, Transaction.amount, Transaction.note).where(
            Transaction.organisation_id == organisation_id,
            Transaction.note != "",
            or_(Transaction.direction == "out", Transaction.dismissed_at.is_not(None)),
        )
    )
    returned: set[str] = set()
    dismissed: set[tuple[str, Decimal]] = set()
    for direction, amount, note in rows:
        for code in find_codes(note):
            if direction == "out":
                returned.add(code)
            else:
                dismissed.add((code, amount))
    return returned, dismissed


def _auto_confirm(session: Session, organisation_id: uuid.UUID, *, lock: bool = False) -> bool | None:
    query = select(Organisation.auto_confirm).where(Organisation.id == organisation_id)
    return session.scalar(query.with_for_update(read=True, key_share=True) if lock else query)


def _in(column: InstrumentedAttribute[uuid.UUID], ids: Iterable[uuid.UUID] | None) -> ColumnElement[bool]:
    """One array parameter instead of thousands of single ones. None means no filter."""
    if ids is None:
        return true()
    return column == any_(literal(list(ids), ARRAY(Uuid())))


def _open_transactions(
    session: Session, organisation_id: uuid.UUID, ids: Iterable[uuid.UUID] | None = None
) -> dict[uuid.UUID, _OpenTransaction]:
    excluded: defaultdict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    pairs = union_all(
        select(MatchSuggestion.transaction_id, MatchSuggestion.request_id).where(
            MatchSuggestion.organisation_id == organisation_id,
            MatchSuggestion.status == "rejected",
            _in(MatchSuggestion.transaction_id, ids),
        ),
        select(Allocation.transaction_id, Allocation.request_id).where(
            Allocation.organisation_id == organisation_id,
            Allocation.reversed_at.is_(None),
            _in(Allocation.transaction_id, ids),
        ),
    )
    for transaction_id, request_id in session.execute(pairs):
        excluded[transaction_id].add(request_id)

    remaining = Transaction.amount - allocated_amount()
    rows = session.execute(
        select(
            Transaction.id,
            remaining.label("remaining"),
            Transaction.booked_at,
            Transaction.sender_name,
            Transaction.note,
            exists().where(Allocation.transaction_id == Transaction.id).label("touched"),
        ).where(
            Transaction.organisation_id == organisation_id,
            Transaction.direction == "in",
            Transaction.dismissed_at.is_(None),
            remaining > 0,
            _in(Transaction.id, ids),
        )
    )
    return {
        row.id: _OpenTransaction(
            facts=engine.Transaction(
                id=row.id,
                amount=row.remaining,
                direction="in",
                booked_at=row.booked_at,
                sender_name=row.sender_name,
                note=row.note,
            ),
            touched=row.touched,
            excluded=frozenset(excluded.get(row.id, ())),
        )
        for row in rows
    }


def _requests(
    session: Session, organisation_id: uuid.UUID, ids: Iterable[uuid.UUID] | None = None
) -> dict[uuid.UUID, _Request]:
    """Cancelled, closed and paid ones too: money that arrives for them must be explained."""
    balance = balances()
    returned, dismissed = _set_aside_codes(session, organisation_id)
    # Undone confirmations and rejected suggestions count too. Another file layout gives the same bank row a second
    # identity, about which nobody was asked yet.
    still_due = Transaction.amount == PaymentRequest.amount_due - balance.c.paid
    same_amount_before = or_(
        exists().where(
            Allocation.request_id == PaymentRequest.id,
            Transaction.id == Allocation.transaction_id,
            still_due,
        ),
        exists().where(
            MatchSuggestion.request_id == PaymentRequest.id,
            MatchSuggestion.status == "rejected",
            Transaction.id == MatchSuggestion.transaction_id,
            still_due,
        ),
    )
    rows = session.execute(
        select(
            PaymentRequest.id,
            PaymentRequest.reference,
            PaymentRequest.payer_name,
            PaymentRequest.amount_due,
            PaymentRequest.cancelled_at,
            Collection.status,
            Collection.opens_at,
            Collection.closes_at,
            balance.c.paid,
            balance.c.refunded,
            same_amount_before.label("same_amount_before"),
        )
        .join(Collection, Collection.id == PaymentRequest.collection_id)
        .join(balance, balance.c.request_id == PaymentRequest.id)
        .where(PaymentRequest.organisation_id == organisation_id, _in(PaymentRequest.id, ids))
    )
    requests = {}
    for row in rows:
        due = max(row.amount_due - row.paid, ZERO)
        state: Literal["open", "cancelled", "closed", "paid"] = "open"
        if row.cancelled_at is not None:
            state = "cancelled"
        elif due == 0:
            state = "paid"
        elif row.status != "open":
            state = "closed"
        requests[row.id] = _Request(
            facts=engine.Request(
                id=row.id,
                reference=row.reference,
                payer_name=row.payer_name,
                due=due,
                state=state,
                opens_at=row.opens_at,
                closes_at=row.closes_at,
            ),
            needs_person=(
                row.refunded > 0
                or row.same_amount_before
                or row.reference in returned
                or (row.reference, due) in dismissed
            ),
        )
    return requests


def _open_suggestions(
    session: Session, organisation_id: uuid.UUID, ids: Iterable[uuid.UUID] | None = None
) -> dict[uuid.UUID, dict[uuid.UUID, tuple[uuid.UUID, _Suggestion]]]:
    """By transaction and request: the row's id and what it says."""
    rows = session.execute(
        select(
            MatchSuggestion.id,
            MatchSuggestion.transaction_id,
            MatchSuggestion.request_id,
            MatchSuggestion.rule,
            MatchSuggestion.amount,
            MatchSuggestion.score,
            MatchSuggestion.reasons,
        ).where(
            MatchSuggestion.organisation_id == organisation_id,
            MatchSuggestion.status == "open",
            _in(MatchSuggestion.transaction_id, ids),
        )
    )
    suggestions: defaultdict[uuid.UUID, dict[uuid.UUID, tuple[uuid.UUID, _Suggestion]]] = defaultdict(dict)
    for row in rows:
        suggestion = _Suggestion(row.rule, row.amount, row.score, row.reasons)
        suggestions[row.transaction_id][row.request_id] = (row.id, suggestion)
    return suggestions


def _save_suggestions(
    session: Session,
    organisation_id: uuid.UUID,
    transaction_ids: set[uuid.UUID],
    wanted: dict[uuid.UUID, dict[uuid.UUID, _Suggestion]],
    confirmed: dict[uuid.UUID, tuple[uuid.UUID, _Suggestion]],
) -> None:
    """Replaces the open suggestions of these locked transactions. Suggestions that say the same stay as they are.

    An automatic confirmation is kept as an accepted suggestion, so its reasons can be read later.
    """
    # Read again, because the first read was before the locks.
    saved = _open_suggestions(session, organisation_id, transaction_ids)
    outdated: list[uuid.UUID] = []
    new: list[dict[str, Any]] = []

    def add(transaction_id: uuid.UUID, request_id: uuid.UUID, suggestion: _Suggestion, status: str) -> None:
        new.append(
            {
                "organisation_id": organisation_id,
                "transaction_id": transaction_id,
                "request_id": request_id,
                "rule": suggestion.rule,
                "amount": suggestion.amount,
                "score": suggestion.score,
                "reasons": suggestion.reasons,
                "engine_version": engine.ENGINE_VERSION,
                "status": status,
            }
        )

    for transaction_id in transaction_ids:
        before = saved.get(transaction_id, {})
        after = wanted.get(transaction_id, {})
        outdated += [
            row_id
            for request_id, (row_id, suggestion) in before.items()
            if after.get(request_id) != suggestion
        ]
        for request_id, suggestion in after.items():
            if request_id not in before or before[request_id][1] != suggestion:
                add(transaction_id, request_id, suggestion, "open")
        if transaction_id in confirmed:
            add(transaction_id, *confirmed[transaction_id], "accepted")

    if outdated:
        # Before the insert: a transaction-request pair has at most one open suggestion.
        session.execute(
            update(MatchSuggestion)
            .where(MatchSuggestion.organisation_id == organisation_id, _in(MatchSuggestion.id, outdated))
            .values(status="superseded")
            .execution_options(synchronize_session=False)
        )
    if new:
        session.execute(insert(MatchSuggestion), new)
