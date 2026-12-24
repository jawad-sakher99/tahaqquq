"""Decides which payment request a bank transaction pays for, with the rules M1 to M8 of docs/adr/0001.

Pure: no database, clock, randomness or network, and the order of the input never changes the result.
Only M1 confirms. Everything that is not certain becomes a suggestion for a person.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from app.core.money import format_money
from app.matching.names import Token, compare, name_tokens, token_keys
from app.matching.reference import find_bare_codes, find_codes, find_near_codes, has_unread_code, neighbours

ENGINE_VERSION = "2"

MAX_CANDIDATES = 5
SIMILAR_NAME = 60
WINNER_NAME = 80
WINNER_MARGIN = 15

Direction = Literal["in", "out"]
State = Literal["open", "cancelled", "closed", "paid"]
Rule = Literal["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8"]
Outcome = Literal["confirm", "review", "unmatched"]
# {"code": ..., plus values}. Every value is a string.
Reason = dict[str, Any]


@dataclass(frozen=True)
class Transaction:
    id: UUID
    amount: Decimal
    direction: Direction
    booked_at: datetime
    sender_name: str
    note: str


@dataclass(frozen=True)
class Request:
    id: UUID
    reference: str
    payer_name: str
    due: Decimal  # What is still owed, not the original amount.
    state: State
    opens_at: datetime | None
    closes_at: datetime | None


@dataclass(frozen=True)
class Config:
    auto_confirm: bool = True
    # (transaction id, request id) pairs that a person rejected.
    rejected_pairs: frozenset[tuple[UUID, UUID]] = frozenset()


@dataclass(frozen=True)
class Candidate:
    request_id: UUID
    amount: Decimal
    score: int
    reasons: list[Reason]


@dataclass(frozen=True)
class Decision:
    transaction_id: UUID
    rule: Rule
    outcome: Outcome
    candidates: list[Candidate]


@dataclass(frozen=True)
class _Note:
    """What the codes in one bank note point to, without the pairs a person rejected."""

    found: list[Request]
    # Requests that a mistyped or incomplete code may mean, with what was written.
    typos: list[tuple[Request, str]]
    # Every code is whole, valid and known, and nothing else in the note looks like a code.
    clear: bool


def match(transactions: Iterable[Transaction], requests: Iterable[Request], config: Config) -> list[Decision]:
    """One decision per transaction, sorted by transaction id."""
    known = [
        replace(request, state="paid") if request.state == "open" and request.due <= 0 else request
        for request in sorted(requests, key=lambda request: request.id)
    ]
    by_code: dict[str, list[Request]] = {}
    for request in known:
        by_code.setdefault(request.reference, []).append(request)

    ordered = [
        (
            transaction,
            _read_note(transaction, by_code, config.rejected_pairs) if _is_income(transaction) else None,
        )
        for transaction in sorted(transactions, key=lambda transaction: transaction.id)
    ]
    uses: Counter[UUID] = Counter()
    for _, note in ordered:
        if note:
            uses.update(request.id for request in note.found)
            uses.update(request.id for request, written in note.typos if written == request.reference)

    # A request that one transaction pays for certain is no longer a candidate for the other transactions.
    certain = {
        note.found[0].id
        for transaction, note in ordered
        if note and config.auto_confirm and _is_exact(transaction, note) and uses[note.found[0].id] == 1
    }
    names = _NameIndex(
        [request for request in known if request.state == "open" and request.id not in certain]
    )
    return [
        _by_code(transaction, note, uses, certain, config)
        or _by_hints(transaction, note, names, certain, config)
        if note
        else _unmatched(transaction)
        for transaction, note in ordered
    ]


def _is_income(transaction: Transaction) -> bool:
    return transaction.direction == "in" and transaction.amount > 0


def _read_note(
    transaction: Transaction, by_code: dict[str, list[Request]], rejected: frozenset[tuple[UUID, UUID]]
) -> _Note:
    codes = find_codes(transaction.note)
    owners = [by_code.get(code, []) for code in codes]

    typos: dict[UUID, tuple[Request, str]] = {}
    for code in find_bare_codes(transaction.note):
        for request in by_code.get(code, []):
            typos.setdefault(request.id, (request, code))
    # A valid code that nobody has can still be a typo: the check character misses 0 swapped with Z.
    unknown = [code for code in codes if code not in by_code]
    for written in find_near_codes(transaction.note) + unknown:
        for code in neighbours(written):
            for request in by_code.get(code, []):
                typos.setdefault(request.id, (request, written))
    others = [typo for typo in typos.values() if typo[0].reference not in codes]

    return _Note(
        found=[r for requests in owners for r in requests if (transaction.id, r.id) not in rejected],
        typos=[typo for typo in others if (transaction.id, typo[0].id) not in rejected],
        clear=(
            all(
                len(requests) == 1 and (transaction.id, requests[0].id) not in rejected for requests in owners
            )
            and not others
            and not has_unread_code(transaction.note)
        ),
    )


def _is_exact(transaction: Transaction, note: _Note) -> bool:
    return (
        note.clear
        and len(note.found) == 1
        and note.found[0].state == "open"
        and transaction.amount == note.found[0].due
    )


def _by_code(
    transaction: Transaction, note: _Note, uses: Counter[UUID], certain: set[UUID], config: Config
) -> Decision | None:
    """M1, M2, M3 and M7, or M6 when the codes in the note do not tell one clear story."""
    if not note.found:
        return None

    def candidate(request: Request, amount: Decimal, score: int, *extra: Reason) -> Candidate:
        reasons: list[Reason] = [{"code": "code_exact", "reference": request.reference}]
        if request.state != "open":
            reasons.append({"code": f"request_{request.state}"})
        reasons += extra
        if uses[request.id] > 1:
            reasons.append({"code": "code_shared", "count": str(uses[request.id])})
        return Candidate(request.id, amount, score, reasons)

    first = note.found[0]
    if any(request.state != "open" for request in note.found):
        late = [
            candidate(
                request,
                transaction.amount if len(note.found) == 1 else _share(transaction, request),
                50,
                *_amount_reasons(transaction, request),
            )
            for request in note.found
        ]
        return Decision(transaction.id, "M7", "review", late)

    if _is_exact(transaction, note):
        amount = _amount_reasons(transaction, first)
        if first.id in certain:
            return Decision(transaction.id, "M1", "confirm", [candidate(first, first.due, 100, *amount)])
        off: list[Reason] = [] if config.auto_confirm else [{"code": "auto_confirm_off"}]
        return Decision(transaction.id, "M1", "review", [candidate(first, first.due, 95, *amount, *off)])

    if note.clear and len(note.found) == 1:
        reasons = _amount_reasons(transaction, first)
        return Decision(transaction.id, "M2", "review", [candidate(first, transaction.amount, 90, *reasons)])

    total = sum((request.due for request in note.found), Decimal())
    if note.clear and transaction.amount == total:
        split: Reason = {"code": "split_total", "total": format_money(total), "count": str(len(note.found))}
        parts = [candidate(request, request.due, 90, split) for request in note.found]
        return Decision(transaction.id, "M3", "review", parts)

    unclear = [
        candidate(request, _share(transaction, request), 60, *_amount_reasons(transaction, request))
        for request in note.found
    ]
    candidates = unclear + _typo_candidates(transaction, note, certain)
    return _several(transaction, candidates, len(candidates))


def _by_hints(
    transaction: Transaction, note: _Note, names: "_NameIndex", certain: set[UUID], config: Config
) -> Decision:
    """M4, M5, M6 and M8: no usable code, so the best result is a suggestion."""
    typos = _typo_candidates(transaction, note, certain)
    if len(typos) == 1 and any(reason["code"] == "amount_exact" for reason in typos[0].reasons):
        return Decision(transaction.id, "M4", "review", typos)

    similar = [
        (score, request)
        for score, request in names.find(transaction.sender_name, transaction.amount)
        if (transaction.id, request.id) not in config.rejected_pairs
    ]
    if typos:
        shown = {candidate.request_id for candidate in typos}
        similar = [(score, request) for score, request in similar if request.id not in shown]
    elif not similar:
        return _unmatched(transaction)
    # One price and one common name can fit hundreds of people, and only the first few are shown.
    candidates = [_name_candidate(transaction, r, score) for score, r in similar[:MAX_CANDIDATES]]
    if typos:
        return _several(transaction, typos + candidates, len(typos) + len(similar))

    best, winner = similar[0]
    second = similar[1][0] if len(similar) > 1 else 0
    if best >= WINNER_NAME and best - second >= WINNER_MARGIN and _inside_dates(transaction, winner):
        return Decision(transaction.id, "M5", "review", candidates[:1])
    return _several(transaction, candidates, len(similar))


def _typo_candidates(transaction: Transaction, note: _Note, certain: set[UUID]) -> list[Candidate]:
    return [
        Candidate(
            request.id,
            _share(transaction, request),
            80 if transaction.amount == request.due else 50,
            [
                {"code": "code_typo", "written": written, "reference": request.reference},
                *_amount_reasons(transaction, request),
            ],
        )
        for request, written in sorted(
            note.typos, key=lambda typo: (typo[0].due != transaction.amount, typo[0].id)
        )
        if request.state == "open" and request.id not in certain
    ]


def _name_candidate(transaction: Transaction, request: Request, similarity: int) -> Candidate:
    reasons: list[Reason] = [
        {"code": "name_similar", "score": str(similarity)},
        *_amount_reasons(transaction, request),
    ]
    if _inside_dates(transaction, request):
        reasons.append({"code": "dates_inside"})
    # A name never scores as high as a code, even a mistyped one.
    return Candidate(request.id, request.due, similarity * 3 // 4, reasons)


def _several(transaction: Transaction, candidates: list[Candidate], count: int) -> Decision:
    """`count` is how many fit, which can be more than the candidates that are passed on."""
    shown = candidates[:MAX_CANDIDATES]
    if count > 1:
        several: Reason = {"code": "several_candidates", "count": str(count)}
        shown = [replace(candidate, reasons=[*candidate.reasons, several]) for candidate in shown]
    return Decision(transaction.id, "M6", "review", shown)


def _unmatched(transaction: Transaction) -> Decision:
    return Decision(transaction.id, "M8", "unmatched", [])


def _share(transaction: Transaction, request: Request) -> Decimal:
    """What this request alone could take. Always above zero, because a suggestion of nothing is useless."""
    return min(transaction.amount, request.due) if request.due > 0 else transaction.amount


def _amount_reasons(transaction: Transaction, request: Request) -> list[Reason]:
    if request.due <= 0:
        return []
    if transaction.amount == request.due:
        return [{"code": "amount_exact", "amount": format_money(request.due)}]
    return [
        {
            "code": "amount_less" if transaction.amount < request.due else "amount_more",
            "expected": format_money(request.due),
            "received": format_money(transaction.amount),
        }
    ]


def _inside_dates(transaction: Transaction, request: Request) -> bool:
    # Many statements have no time of day, so a transfer on the opening day can look a few hours too early.
    after_opening = request.opens_at is None or transaction.booked_at + timedelta(days=1) > request.opens_at
    return after_opening and (request.closes_at is None or transaction.booked_at <= request.closes_at)


class _NameIndex:
    """Finds open requests with one exact amount and a similar name. Each different name is compared once."""

    def __init__(self, requests: list[Request]) -> None:
        people: defaultdict[tuple[Decimal, tuple[Token, ...]], list[Request]] = defaultdict(list)
        for request in requests:
            people[request.due, name_tokens(request.payer_name)].append(request)
        self._people = list(people.values())
        self._names = [tokens for _, tokens in people]
        self._by_key: defaultdict[tuple[Decimal, str], list[int]] = defaultdict(list)
        self._hits: dict[tuple[Decimal, Token], list[int]] = {}
        self._found: dict[tuple[Decimal, tuple[Token, ...]], list[tuple[int, Request]]] = {}
        for index, (amount, tokens) in enumerate(people):
            for key in dict.fromkeys(key for token in tokens for key in token_keys(token)):
                self._by_key[amount, key].append(index)

    def find(self, name: str, amount: Decimal) -> list[tuple[int, Request]]:
        """Requests with a similar name, best first."""
        tokens = name_tokens(name)
        found = self._found.get((amount, tokens))
        if found is None:
            found = self._found[amount, tokens] = self._search(tokens, amount)
        return found

    def _search(self, tokens: tuple[Token, ...], amount: Decimal) -> list[tuple[int, Request]]:
        words: Counter[int] = Counter()
        for token in tokens:
            words.update(self._requests_with(amount, token))
        # One shared word cannot reach SIMILAR_NAME unless one of the names is a single word.
        scored = [
            (compare(tokens, self._names[index]), self._people[index])
            for index, count in words.items()
            if count >= min(2, len(tokens), len(self._names[index]))
        ]
        similar = [
            (score, request) for score, people in scored if score >= SIMILAR_NAME for request in people
        ]
        return sorted(similar, key=lambda item: (-item[0], item[1].id))

    def _requests_with(self, amount: Decimal, token: Token) -> list[int]:
        hits = self._hits.get((amount, token))
        if hits is None:
            keys = token_keys(token)
            hits = list(dict.fromkeys(i for key in keys for i in self._by_key.get((amount, key), [])))
            self._hits[amount, token] = hits
        return hits
