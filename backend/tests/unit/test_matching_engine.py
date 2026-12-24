import random
import time
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import product
from typing import Any
from uuid import UUID

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.matching.engine import (
    ENGINE_VERSION,
    Candidate,
    Config,
    Decision,
    Direction,
    Request,
    State,
    Transaction,
    match,
)
from app.matching.reference import ALPHABET, check_character, find_codes, is_valid

OPENS = datetime(2026, 10, 1, tzinfo=UTC)
CLOSES = datetime(2026, 11, 30, tzinfo=UTC)
FILS = Decimal("0.001")
DUE = Decimal("20.000")


def code_of(body: str) -> str:
    return f"TQ-{body}{check_character(body)}"


A, B, C, UNKNOWN = (code_of(body) for body in ("7K3M9", "4RW8D", "HN52V", "B6J9S"))


def rid(number: int) -> UUID:
    return UUID(int=1000 + number)


def tid(number: int) -> UUID:
    return UUID(int=number)


def req(
    number: int = 1,
    reference: str = A,
    name: str = "سارة منصور",
    due: Decimal = DUE,
    state: State = "open",
    opens_at: datetime | None = OPENS,
    closes_at: datetime | None = CLOSES,
) -> Request:
    return Request(rid(number), reference, name, due, state, opens_at, closes_at)


def tx(
    note: str = "",
    amount: Decimal = DUE,
    number: int = 1,
    sender: str = "",
    direction: Direction = "in",
    booked_at: datetime = OPENS + timedelta(days=5),
) -> Transaction:
    return Transaction(tid(number), amount, direction, booked_at, sender, note)


def one(transaction: Transaction, *requests: Request, config: Config | None = None) -> Decision:
    (decision,) = match([transaction], requests, config or Config())
    return decision


def ids(decision: Decision) -> list[UUID]:
    return [candidate.request_id for candidate in decision.candidates]


def reason_codes(candidate: Candidate) -> set[str]:
    return {reason["code"] for reason in candidate.reasons}


def typo(code: str, place: int = 5) -> str:
    return code[:place] + ("W" if code[place] != "W" else "X") + code[place + 1 :]


# M1


@pytest.mark.parametrize(
    "note",
    [
        A,
        A.lower(),
        A.replace("-", ""),
        f"TQ {A[3:6]} {A[6:]}",
        A.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")),
        A.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")),
        f"\u200f{A}\u200e",
        f"رسوم الورشة{A}شكرا",
        f"{A} {A}",
        f"{A} 25 JOD",
        f"CliQ transfer {A}, thanks.",
    ],
)
def test_m1_confirms_one_clear_code_with_the_exact_amount(note: str) -> None:
    decision = one(tx(note, sender="KHALED HADDAD"), req(), req(2, B))
    assert (decision.rule, decision.outcome) == ("M1", "confirm")
    (candidate,) = decision.candidates
    assert (candidate.request_id, candidate.amount) == (rid(1), DUE)
    assert {"code_exact", "amount_exact"} <= reason_codes(candidate)


def test_m1_reads_o_i_and_l_as_digits() -> None:
    code = code_of("01H10")
    decision = one(tx(f"tq-oiHl{'o'}{code[-1]}"), req(reference=code))
    assert decision.outcome == "confirm"


NEVER_M1 = {
    "a second code that nobody has": f"{A} {UNKNOWN}",
    "a second code of another request": f"{A} {B}",
    "a second code with a typo": f"{A} {typo(B)}",
    "the start of a second code": f"{A} TQ-4R",
    "only the prefix of a second code": f"{A} TQ",
    "a second code without its prefix": f"{A} {B[3:]}",
    "glued to a word before": f"REF{A}",
    "glued to a word after": f"{A}PAID",
    "glued to a digit": f"{A}5",
    "without the prefix": A[3:],
    "with half the prefix": f"T{A[3:]}",
    "with a colon inside": f"TQ:{A[3:]}",
    "with a dot inside": f"TQ-{A[3:6]}.{A[6:]}",
    "one wrong character": typo(A),
    "one character missing": A[:-1],
    "two characters swapped": A[:3] + A[4] + A[3] + A[5:],
    "two codes glued together": f"{A}{B}",
}


@pytest.mark.parametrize("note", NEVER_M1.values(), ids=NEVER_M1)
def test_a_note_that_is_not_certain_is_never_m1_but_still_suggests_the_payer(note: str) -> None:
    decision = one(tx(note), req(), req(2, B))
    assert decision.rule != "M1"
    assert decision.outcome == "review"
    assert rid(1) in ids(decision)


@pytest.mark.parametrize("direction", ["out", "in"])
def test_money_that_is_not_income_pays_for_nothing(direction: Direction) -> None:
    amounts = [DUE] if direction == "out" else [Decimal(0), -DUE]
    for amount in amounts:
        decision = one(tx(A, amount, direction=direction, sender="سارة منصور"), req(due=abs(amount)))
        assert (decision.rule, decision.outcome, decision.candidates) == ("M8", "unmatched", [])


def test_outgoing_money_with_the_code_does_not_hold_back_the_real_payment() -> None:
    decisions = match([tx(A, number=1), tx(A, number=2, direction="out")], [req()], Config())
    assert [d.outcome for d in decisions] == ["confirm", "unmatched"]


def test_two_requests_with_one_reference_are_never_confirmed() -> None:
    decision = one(tx(A), req(1), req(2, name="KHALED HADDAD"))
    assert decision.outcome == "review"
    assert set(ids(decision)) == {rid(1), rid(2)}


@pytest.mark.parametrize("difference", [FILS, -FILS])
def test_m2_when_the_amount_is_off_by_one_fils(difference: Decimal) -> None:
    decision = one(tx(A, DUE + difference), req())
    assert (decision.rule, decision.outcome) == ("M2", "review")
    (candidate,) = decision.candidates
    assert candidate.amount == DUE + difference
    assert ("amount_more" if difference > 0 else "amount_less") in reason_codes(candidate)


def test_auto_confirm_off_sends_m1_to_review_with_the_reason() -> None:
    decision = one(tx(A), req(), config=Config(auto_confirm=False))
    assert (decision.rule, decision.outcome) == ("M1", "review")
    assert "auto_confirm_off" in reason_codes(decision.candidates[0])


# M3


def test_m3_splits_the_exact_total_of_several_people() -> None:
    requests = [req(1, A), req(2, B, due=Decimal("7.500")), req(3, C, due=FILS)]
    decision = one(tx(f"{B} و {A}, {C}", Decimal("27.501")), *requests)
    assert (decision.rule, decision.outcome) == ("M3", "review")
    assert {c.request_id: c.amount for c in decision.candidates} == {r.id: r.due for r in requests}


@pytest.mark.parametrize("difference", [FILS, -FILS])
def test_a_total_off_by_one_fils_is_m6_without_a_ready_split(difference: Decimal) -> None:
    decision = one(tx(f"{A} {B}", 2 * DUE + difference), req(1, A), req(2, B))
    assert (decision.rule, decision.outcome) == ("M6", "review")
    assert set(ids(decision)) == {rid(1), rid(2)}
    assert all("split_total" not in reason_codes(c) for c in decision.candidates)


def test_an_exact_total_with_an_unknown_code_beside_it_is_not_m3() -> None:
    decision = one(tx(f"{A} {B} {UNKNOWN}", 2 * DUE), req(1, A), req(2, B))
    assert decision.rule == "M6"


# M4


@pytest.mark.parametrize(
    "written",
    [typo(A, place) for place in range(3, 9)]
    + ["TQ-" + A[3:place] + A[place + 1 :] for place in range(3, 9)]
    + [A[:place] + "W" + A[place:] for place in range(3, 10)]
    + [A[:place] + A[place + 1] + A[place] + A[place + 2 :] for place in range(3, 8)],
)
def test_m4_suggests_the_one_request_a_single_step_away(written: str) -> None:
    decision = one(tx(f"رسوم {written}"), req(), req(2, B))
    assert (decision.rule, decision.outcome) == ("M4", "review")
    assert ids(decision) == [rid(1)]
    assert "code_typo" in reason_codes(decision.candidates[0])


def test_a_typo_with_another_amount_is_not_m4() -> None:
    decision = one(tx(typo(A), DUE + FILS), req())
    assert (decision.rule, decision.outcome) == ("M6", "review")


def test_a_typo_between_two_requests_is_m6_with_both() -> None:
    middle = "7K3M9"
    written, first, second = _between(middle)
    decision = one(tx(written), req(1, first), req(2, second))
    assert decision.rule == "M6"
    assert set(ids(decision)) == {rid(1), rid(2)}
    assert all("several_candidates" in reason_codes(c) for c in decision.candidates)


def _between(body: str) -> tuple[str, str, str]:
    """An invalid code and two valid ones that each differ from it in one character."""
    first = code_of(body)
    for place, character in product(range(3, 8), ALPHABET):
        written = first[:place] + character + first[place + 1 :]
        for other in ALPHABET:
            second = written[:-1] + other
            if written != first and second != first and is_valid(second):
                return written, first, second
    raise AssertionError("no such pair")


def test_a_typo_never_suggests_a_request_that_is_not_open() -> None:
    assert one(tx(typo(A)), req(state="cancelled")).rule == "M8"


# M5 and M6 by name


def test_m5_needs_name_amount_dates_and_one_clear_winner() -> None:
    decision = one(tx("رسوم", sender="SARAH MANSOUR"), req(), req(2, B, "KHALED HADDAD"))
    assert (decision.rule, decision.outcome, ids(decision)) == ("M5", "review", [rid(1)])
    assert {"name_similar", "amount_exact", "dates_inside"} <= reason_codes(decision.candidates[0])


@pytest.mark.parametrize("difference", [FILS, -FILS])
def test_a_name_with_another_amount_is_unmatched(difference: Decimal) -> None:
    assert one(tx(sender="سارة منصور", amount=DUE + difference), req()).rule == "M8"


@pytest.mark.parametrize("booked_at", [CLOSES + timedelta(seconds=1), OPENS - timedelta(days=1)])
def test_a_name_outside_the_dates_is_never_a_winner(booked_at: datetime) -> None:
    decision = one(tx(sender="سارة منصور", booked_at=booked_at), req())
    assert (decision.rule, decision.outcome) == ("M6", "review")
    assert "dates_inside" not in reason_codes(decision.candidates[0])


def test_a_statement_without_times_still_counts_on_the_opening_day() -> None:
    opens = datetime(2026, 10, 1, 9, tzinfo=UTC)
    midnight = datetime(2026, 9, 30, 21, tzinfo=UTC)
    assert one(tx(sender="سارة منصور", booked_at=midnight), req(opens_at=opens)).rule == "M5"


def test_namesakes_are_m6_with_none_preferred() -> None:
    decision = one(tx(sender="سارة منصور"), req(1, A), req(2, B))
    assert (decision.rule, set(ids(decision))) == ("M6", {rid(1), rid(2)})
    assert len({c.score for c in decision.candidates}) == 1


def test_at_most_five_candidates_are_shown_and_the_real_number_is_told() -> None:
    requests = [req(n, code_of(f"0000{n}")) for n in range(1, 9)]
    decision = one(tx(sender="سارة منصور"), *requests)
    assert decision.rule == "M6"
    assert len(decision.candidates) == 5
    assert {"code": "several_candidates", "count": "8"} in decision.candidates[0].reasons


def test_typos_and_names_are_counted_together_without_repeats() -> None:
    requests = [req(1, A, due=DUE + FILS), *(req(n, code_of(f"0000{n}")) for n in range(2, 9)), req(9, C)]
    decision = one(tx(f"{typo(A)} {typo(C)}", sender="سارة منصور"), *requests)
    assert ids(decision)[:2] == [rid(9), rid(1)]
    assert len(set(ids(decision))) == 5
    assert {"code": "several_candidates", "count": "9"} in decision.candidates[0].reasons


def test_a_name_never_scores_as_high_as_a_mistyped_code() -> None:
    by_name = one(tx(sender="سارة منصور"), req()).candidates[0].score
    by_typo = one(tx(typo(A)), req()).candidates[0].score
    by_code = one(tx(A), req()).candidates[0].score
    assert by_name < by_typo < by_code


# M7 and M8


@pytest.mark.parametrize("state", ["cancelled", "closed", "paid"])
def test_m7_for_the_code_of_a_request_that_takes_no_money(state: State) -> None:
    decision = one(tx(A), req(state=state, due=Decimal(0) if state == "paid" else DUE))
    assert (decision.rule, decision.outcome) == ("M7", "review")
    (candidate,) = decision.candidates
    assert f"request_{state}" in reason_codes(candidate)
    assert candidate.amount == DUE


def test_an_open_request_that_owes_nothing_counts_as_paid() -> None:
    decision = one(tx(A), req(due=Decimal(0)))
    assert (decision.rule, decision.outcome) == ("M7", "review")


@pytest.mark.parametrize("state", ["cancelled", "closed", "paid"])
def test_one_dead_request_among_several_codes_makes_it_m7_and_not_m3(state: State) -> None:
    decision = one(tx(f"{A} {B}", 2 * DUE), req(1, A), req(2, B, state=state))
    assert (decision.rule, decision.outcome) == ("M7", "review")
    assert set(ids(decision)) == {rid(1), rid(2)}


@pytest.mark.parametrize("note", ["", "راتب", UNKNOWN, "TQ-2026", "Order 7K3M9P"])
def test_m8_when_nothing_fits(note: str) -> None:
    decision = one(tx(note, sender="KHALED HADDAD"), req())
    assert (decision.rule, decision.outcome, decision.candidates) == ("M8", "unmatched", [])


# One code in several transactions


@pytest.mark.parametrize(
    ("second_note", "second_amount"),
    [
        (A, DUE),
        (A, FILS),
        (f"{A} {B}", 2 * DUE),
        (f"REF{A}", DUE),
        (A[3:], DUE),
        (f"{A} {UNKNOWN}", DUE),
    ],
    ids=["exact twice", "small part", "inside a split", "glued", "without prefix", "beside an unknown code"],
)
def test_a_code_used_by_two_transactions_confirms_neither(second_note: str, second_amount: Decimal) -> None:
    transactions = [tx(A, number=1), tx(second_note, second_amount, number=2)]
    decisions = match(transactions, [req(1, A), req(2, B)], Config())
    assert all(decision.outcome != "confirm" for decision in decisions)
    assert "code_shared" in reason_codes(decisions[0].candidates[0])


def test_a_request_paid_for_certain_is_not_suggested_to_another_transaction() -> None:
    transactions = [tx(A, number=1), tx(sender="سارة منصور", number=2)]
    decisions = match(transactions, [req(1, A), req(2, B)], Config())
    assert [d.outcome for d in decisions] == ["confirm", "review"]
    assert ids(decisions[1]) == [rid(2)]


# Rejected pairs


@pytest.mark.parametrize(
    "transaction",
    [
        tx(A),
        tx(A, DUE + FILS),
        tx(typo(A)),
        tx(A[3:]),
        tx(sender="سارة منصور"),
        tx(f"{A} {B}", 2 * DUE),
        tx(f"{A} {B}"),
    ],
    ids=["M1", "M2", "M4", "bare", "M5", "M3", "M6"],
)
def test_a_rejected_pair_is_never_suggested_again_and_blocks_m1(transaction: Transaction) -> None:
    config = Config(rejected_pairs=frozenset({(tid(1), rid(1))}))
    decision = one(transaction, req(1, A), req(2, B, "KHALED HADDAD"), config=config)
    assert rid(1) not in ids(decision)
    assert decision.outcome != "confirm"


def test_a_rejected_pair_does_not_affect_other_transactions() -> None:
    config = Config(rejected_pairs=frozenset({(tid(9), rid(1)), (tid(1), rid(9))}))
    assert one(tx(A), req(), config=config).outcome == "confirm"


# Any input

amounts = st.sampled_from([DUE, DUE + FILS, 2 * DUE, Decimal("5.000")])
fragments = st.sampled_from(
    [A, B, C, UNKNOWN, A.lower(), A[3:], B[:-1], typo(A), typo(C), f"X{B}", f"{C}7", "TQ", "رسوم", "25 JOD"]
)
people = st.sampled_from(["سارة منصور", "SARA MANSOUR", "سارة الخطيب", "منصور سارة", "KHALED HADDAD", ""])


@st.composite
def worlds(draw: st.DrawFn) -> tuple[list[Transaction], list[Request], Config]:
    requests = [
        req(
            n,
            draw(st.sampled_from([A, B, C, code_of(f"1111{n}")])),
            draw(people),
            draw(amounts | st.just(Decimal(0))),
            draw(st.sampled_from(["open", "open", "open", "open", "cancelled", "closed", "paid"])),
        )
        for n in range(1, draw(st.integers(1, 7)))
    ]
    transactions = [
        tx(
            " ".join(draw(st.lists(fragments, max_size=3))),
            draw(amounts),
            n,
            draw(people),
            draw(st.sampled_from(["in", "in", "in", "in", "out"])),
        )
        for n in range(1, draw(st.integers(1, 7)))
    ]
    pairs = st.tuples(st.sampled_from([t.id for t in transactions] or [tid(1)]), st.integers(1, 6).map(rid))
    config = Config(draw(st.booleans()), draw(st.frozensets(pairs, max_size=3)))
    return transactions, requests, config


@settings(max_examples=400, deadline=None)
@given(worlds(), st.randoms())
def test_shuffling_the_input_never_changes_the_result(world: Any, rng: random.Random) -> None:
    transactions, requests, config = world
    expected = match(transactions, requests, config)
    rng.shuffle(transactions)
    rng.shuffle(requests)
    assert match(transactions, requests, config) == expected


@settings(max_examples=400, deadline=None)
@given(worlds())
def test_what_holds_for_every_decision(world: Any) -> None:
    transactions, requests, config = world
    decisions = match(transactions, requests, config)
    assert [d.transaction_id for d in decisions] == sorted(t.id for t in transactions)

    by_id = {t.id: t for t in transactions}
    owed = {r.id: r for r in requests}
    confirmed: list[UUID] = []
    for decision in decisions:
        transaction = by_id[decision.transaction_id]
        assert (decision.outcome == "unmatched") == (decision.rule == "M8") == (not decision.candidates)
        assert len(set(ids(decision))) == len(decision.candidates)
        assert all(c.amount > 0 and 0 <= c.score <= 100 and c.reasons for c in decision.candidates)
        assert not {(decision.transaction_id, r) for r in ids(decision)} & config.rejected_pairs
        if transaction.direction == "out":
            assert decision.outcome == "unmatched"
        if decision.outcome == "confirm":
            (candidate,) = decision.candidates
            request = owed[candidate.request_id]
            assert config.auto_confirm
            assert decision.rule == "M1"
            assert request.state == "open"
            assert find_codes(transaction.note) == [request.reference]
            assert transaction.amount == request.due == candidate.amount
            assert sum(r.reference == request.reference for r in requests) == 1
            confirmed.append(request.id)
    assert len(set(confirmed)) == len(confirmed)


def test_no_input_gives_no_decisions() -> None:
    assert match([], [req()], Config()) == []
    assert one(tx(A)).rule == "M8"
    assert ENGINE_VERSION


def _crowd(count: int, rng: random.Random) -> Iterable[str]:
    first = ["Ahmad", "Mohammad", "Omar", "Khaled", "Yousef", "Sara", "Rana", "Lina", "Nour", "Fatima"]
    middle = ["Ali", "Hasan", "Ibrahim", "Saleh", "Issa", "Nabil", "Fadi", "Samir", "Jamal", "Tareq"]
    family = ["Haddad", "Mansour", "Darwish", "Obeidat", "Khatib", "Najjar", "Zoubi", "Majali", "Awad"]
    return [f"{rng.choice(first)} {rng.choice(middle)} {rng.choice(family)}" for _ in range(count)]


def test_a_full_statement_against_5000_people_with_one_price_stays_fast() -> None:
    rng = random.Random(1)
    references = {code_of("".join(rng.choices(ALPHABET, k=5))) for _ in range(5100)}
    requests = [
        req(n, reference, name)
        for n, (reference, name) in enumerate(
            zip(sorted(references)[:5000], _crowd(5000, rng), strict=True), 1
        )
    ]
    # The worst case: nobody wrote a code, so every row is compared by name.
    transactions = [tx("fees", number=n, sender=name) for n, name in enumerate(_crowd(20_000, rng), 1)]
    started = time.perf_counter()
    decisions = match(transactions, requests, Config())
    seconds = time.perf_counter() - started
    assert len(decisions) == 20_000
    assert seconds < 60, f"{seconds:.1f} s"
