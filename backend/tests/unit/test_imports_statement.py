"""Column suggestions, bad rows and fingerprints. No database."""

import itertools
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.importing.files import MAX_CELL, NO_VALUE, FileProblem, Row, read_sheets
from app.importing.mapping import Mapping, header_signature, read_statement, suggest_mapping
from app.importing.statement import (
    BadRow,
    StatementRow,
    StoredRow,
    interpret,
    is_partial_day,
    may_repeat,
)

SIGNED: dict[str, Any] = {
    "header_row": 0,
    "date": 0,
    "date_format": "DMY",
    "amount_mode": "signed",
    "amount": 1,
}
FULL = Mapping(**SIGNED, sender=2, note=3, reference=4)
SPLIT = Mapping(header_row=0, date=0, date_format="DMY", amount_mode="split", credit=1, debit=2)


def table(*lines: list[str]) -> list[Row]:
    return [Row(line, cells) for line, cells in enumerate(lines, start=1)]


def read(mapping: Mapping, *lines: list[str]) -> tuple[list[StatementRow], list[BadRow]]:
    width = max(map(len, lines))
    return interpret(table([f"h{n}" for n in range(width)], *lines), mapping)


def one(*cells: str) -> StatementRow:
    [row], bad = read(FULL, list(cells))
    assert not bad
    return row


def row(
    day: str = "01/10/2026",
    amount: str = "5.000",
    sender: str = "Sami",
    note: str = "fee",
    reference: str = "",
) -> StatementRow:
    return one(day, amount, sender, note, reference)


# Suggestions


@pytest.mark.parametrize(
    ("header", "columns"),
    [
        (["Date", "Amount"], {"date": 0, "amount": 1}),
        (["Value Date", "Booking Date", "AMOUNT (JOD)"], {"date": 1, "amount": 2}),
        (["التاريخ", "المبلغ بالدينار", "اسم المُرسِل"], {"date": 0, "amount": 1, "sender": 2}),
        (["تاريخ الحركة", "إيداع", "سحب", "البيان"], {"date": 0, "credit": 1, "debit": 2, "note": 3}),
        (["Date", "Credit", "Debit", "Amount"], {"date": 0, "credit": 1, "debit": 2}),
        (["Date", "Amount", "Ref. No.", "Details"], {"date": 0, "amount": 1, "reference": 2, "note": 3}),
    ],
)
def test_known_headers_are_suggested(header: list[str], columns: dict[str, int]) -> None:
    mapping, _ = suggest_mapping(table(["Example bank"], header, ["13/10/2026"] * len(header)))
    assert mapping is not None
    fields = ("date", "amount", "credit", "debit", "sender", "note", "reference")
    assert mapping.header_row == 1
    assert {field: value for field in fields if (value := getattr(mapping, field)) is not None} == columns


@pytest.mark.parametrize(
    "header",
    [["Date", "Balance"], ["Amount", "Name"], ["Date", "Credit"], ["Date", "Amount (USD)"], ["a", "b"]],
)
def test_nothing_is_suggested_without_a_certain_date_and_amount(header: list[str]) -> None:
    assert suggest_mapping(table(header, ["13/10/2026", "5"])) == (None, True)


@pytest.mark.parametrize(
    ("dates", "date_format", "ask"),
    [
        (["01/02/2026", "03/04/2026"], "DMY", True),
        (["01/02/2026", "13/04/2026"], "DMY", False),
        (["01/02/2026", "04/13/2026"], "MDY", False),
        (["13/02/2026", "04/13/2026"], "DMY", True),
        (["2026-02-01"], "YMD", False),
    ],
)
def test_a_person_chooses_when_day_and_month_can_be_swapped(
    dates: list[str], date_format: str, ask: bool
) -> None:
    mapping, ambiguous = suggest_mapping(table(["Date", "Amount"], *([day, "5"] for day in dates)))
    assert mapping is not None
    assert (mapping.date_format, ambiguous) == (date_format, ask)


@pytest.mark.parametrize("mark", ["DR", "Dr.", "(dr)", "D", "Debit", "مدين", "سحب"])
def test_unsigned_amounts_with_a_debit_mark_are_never_money_in(mark: str) -> None:
    rows = table(["Date", "Amount", "Type"], ["13/10/2026", "15.000", "CR"], ["13/10/2026", "9.000", mark])
    assert suggest_mapping(rows) == (None, True)
    valid, bad = interpret(rows, Mapping(**SIGNED))
    assert [(kept.direction, kept.amount) for kept in valid] == [("in", Decimal(15))]
    assert bad == [BadRow(3, "direction_unclear")]


def test_a_debit_mark_next_to_a_minus_sign_is_clear() -> None:
    rows = table(["Date", "Amount", "Type"], ["13/10/2026", "15.000", "CR"], ["13/10/2026", "-9.000", "DR"])
    mapping, _ = suggest_mapping(rows)
    assert mapping is not None
    valid, bad = interpret(rows, mapping)
    assert not bad
    assert [kept.direction for kept in valid] == ["in", "out"]


def test_a_debit_word_inside_a_longer_text_is_no_mark() -> None:
    assert row(note="Dr. Sami, debit card").direction == "in"


def test_an_unclear_transaction_above_the_header_is_not_lost_silently() -> None:
    rows = table(["Date", "Amount", "Type"], ["01/10/2026", "5", "DR"], ["02/10/2026", "6", "CR"])
    with pytest.raises(FileProblem) as caught:
        interpret(rows, Mapping(**{**SIGNED, "header_row": 1}))
    assert caught.value.code == "invalid_mapping"


def test_two_sheets_that_could_be_the_statement_are_not_chosen_from() -> None:
    from tests.unit.test_imports_files import workbook

    def second(header: list[str]) -> bytes:
        return workbook(
            ["Date", "Amount"], ["1", 5], prepare=lambda book: book.create_sheet("b").append(header)
        )

    with pytest.raises(FileProblem) as caught:
        read_statement(second(["Date", "Amount"]))
    assert caught.value.code == "several_sheets"
    assert read_statement(second(["Notes"]))[1].cells == ["1", "5"]


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": None},
        {"amount": 0},
        {"note": 1},
        {"amount": 64},
        {"amount": -1},
        {"header_row": 30},
        {"header_row": -1},
        {"date_format": "YDM"},
        {"amount_mode": "split"},
        {"amount_mode": "split", "credit": 1},
        {"unknown": 1},
    ],
)
def test_an_impossible_mapping_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Mapping(**{**SIGNED, **changes})


def test_a_layout_is_recognised_by_its_header_and_not_across_currencies() -> None:
    known = header_signature(Row(1, ["Date", "Amount (JOD)"]))
    assert header_signature(Row(9, ["DATE", "amount (jod)", "", ""])) == known
    assert header_signature(Row(1, ["Date", "Amount (USD)"])) != known
    assert header_signature(Row(1, ["Amount (JOD)", "Date"])) != known


# Bad rows


@pytest.mark.parametrize(
    ("cells", "reason"),
    [
        (["31/02/2026", "5"], "bad_date"),
        (["", "5"], "bad_date"),
        (["Closing balance", "100.000"], "bad_date"),
        (["01/10/2026", "five"], "bad_amount"),
        (["01/10/2026", "5.0001"], "bad_amount"),
        (["01/10/2026", NO_VALUE], "bad_amount"),
        (["01/10/2026", ""], "missing_amount"),
        (["01/10/2026", "—"], "missing_amount"),
        (["01/10/2026"], "missing_amount"),
        (["01/10/2026", "0.000"], "zero_amount"),
        (["01/10/2026", "5", "x" * (MAX_CELL + 1)], "text_too_long"),
        (["01/10/2026", "5", "", "x" * (MAX_CELL + 1)], "text_too_long"),
        (["01/10/2026", "5", "", "", "1" * (MAX_CELL + 1)], "text_too_long"),
    ],
)
def test_a_bad_row_is_named_with_its_line_and_the_others_are_kept(cells: list[str], reason: str) -> None:
    good = ["01/10/2026", "5", "", "", ""]
    valid, bad = interpret(table(["d", "a", "s", "n", "r"], good, cells, good), FULL)
    assert [(problem.line, problem.reason) for problem in bad] == [(3, reason)]
    assert [kept.line for kept in valid] == [2, 4]


@pytest.mark.parametrize(
    ("credit", "debit", "expected"),
    [
        ("5", "", ("in", "5")),
        ("", "5", ("out", "5")),
        ("", "-5", ("out", "5")),
        ("5", "0.000", ("in", "5")),
        ("0.000", "5", ("out", "5")),
        ("5", "5", "both_amounts"),
        ("5", "-1", "both_amounts"),
        ("-5", "", "bad_amount"),
        ("", "", "missing_amount"),
        ("-", "-", "missing_amount"),
        ("0", "0", "zero_amount"),
        ("x", "5", "bad_amount"),
    ],
)
def test_credit_and_debit_columns(credit: str, debit: str, expected: str | tuple[str, str]) -> None:
    valid, bad = read(SPLIT, ["01/10/2026", credit, debit])
    if isinstance(expected, str):
        assert [problem.reason for problem in bad] == [expected]
        assert not valid
    else:
        assert not bad
        assert (valid[0].direction, valid[0].amount) == (expected[0], Decimal(expected[1]))


@pytest.mark.parametrize(
    "text",
    [
        "Date,Amount,Note\n1/10/2026,5.000,a\n1/10/2026,1,234.500,b\n",
        "Date,Note,Amount\n1/10/2026,a,5.000\n1/10/2026,b,1,234.500\n",
        "Date,Amount,Note\n1/10/2026,5.000,a,\n1/10/2026,1,234.500,b,\n",
        "Date,Amount,Note\n1/10/2026,1,234.500,b\n1/10/2026,1,000.000,b\n",
        "Date,Amount,Note,\n1/10/2026,5.000,a,\n1/10/2026,1,234.500,b\n",
        "Date,Note,Amount,\n1/10/2026,a,5.000,\n1/10/2026,b,1,234.500\n",
    ],
    ids=["in-the-middle", "at-the-end", "rows-end-with-comma", "every-row", "header-ends-with-comma", "both"],
)
def test_an_unquoted_thousands_comma_never_imports_one_dinar(text: str) -> None:
    [rows] = read_sheets(text.encode())
    names = rows[0].cells
    mapping = Mapping(**{**SIGNED, "amount": names.index("Amount")}, note=names.index("Note"))
    valid, _ = interpret(rows, mapping)
    assert {kept.amount for kept in valid} <= {Decimal("5.000")}


def test_a_transaction_in_or_above_the_header_is_not_lost_silently() -> None:
    rows = table(["Date", "Amount"], ["01/10/2026", "5"], ["02/10/2026", "6"])
    for header_row in (1, 2):
        with pytest.raises(FileProblem) as caught:
            interpret(rows, Mapping(**{**SIGNED, "header_row": header_row}))
        assert caught.value.code == "invalid_mapping"


@pytest.mark.parametrize("changes", [{"header_row": 5}, {"amount": 9}, {"note": 9}])
def test_a_mapping_outside_the_file_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(FileProblem) as caught:
        interpret(table(["Date", "Amount"], ["01/10/2026", "5"]), Mapping(**{**SIGNED, **changes}))
    assert caught.value.code == "invalid_mapping"


# Fingerprints


def test_every_identical_row_of_a_file_is_kept_and_found_again() -> None:
    line = ["01/10/2026", "5.000", "Sami", "fee", ""]
    three, _ = read(FULL, line, line, line)
    assert len({kept.fingerprint for kept in three}) == 3
    two, _ = read(FULL, line, line)
    assert {kept.fingerprint for kept in two} < {kept.fingerprint for kept in three}


def test_the_spelling_of_the_same_row_does_not_matter() -> None:
    assert (
        one("01/10/2026", "1,234.500", "SAMI  Ali", "Fee", "").fingerprint
        == one("1-10-2026", "١٬٢٣٤٫٥", "sami ali", "fee", "").fingerprint
    )


@pytest.mark.parametrize(
    "other",
    [
        {"day": "02/10/2026"},
        {"day": "01/10/2026 10:00"},
        {"amount": "5.001"},
        {"amount": "-5.000"},
        {"sender": "Rami"},
        {"note": "fee 2"},
        {"reference": "77"},
    ],
)
def test_any_other_value_is_another_transfer(other: dict[str, str]) -> None:
    assert row(**other).fingerprint != row().fingerprint


def test_text_cannot_move_between_sender_and_note() -> None:
    assert row(sender="a b", note="c").fingerprint != row(sender="a", note="b c").fingerprint
    assert row(sender='a","b', note="").fingerprint != row(sender="a", note="b").fingerprint


def test_with_a_bank_reference_a_reworded_note_is_the_same_transfer() -> None:
    first = row(reference="FT001", note="Payment TQ")
    assert row(reference="ft001", note="Paym", sender="S. Ali").fingerprint == first.fingerprint
    assert row(reference="FT001", day="01/10/2026 23:59").fingerprint == first.fingerprint
    for other in ({"amount": "0.250"}, {"amount": "-5.000"}, {"day": "02/10/2026"}, {"reference": "FT002"}):
        assert row(**{"reference": "FT001", **other}).fingerprint != first.fingerprint


@pytest.mark.parametrize("reference", ["-", "000", "TRANSFER", "٠٠", NO_VALUE, "0-0"])
def test_a_reference_that_names_nothing_is_ignored(reference: str) -> None:
    found = row(reference=reference)
    assert found.bank_reference is None
    assert found.fingerprint == row().fingerprint


@pytest.mark.parametrize("reference", ["٧", "A1", "001"])
def test_a_reference_with_any_digit_counts(reference: str) -> None:
    assert row(reference=reference).bank_reference == reference


LINES = st.lists(
    st.tuples(
        st.sampled_from(["01/10/2026", "02/10/2026"]),
        st.sampled_from(["5.000", "-5.000", "7.500"]),
        st.sampled_from(["Sami", "Rami"]),
        st.just(""),
        st.sampled_from(["", "FT1", "FT2"]),
    ).map(list),
    min_size=1,
    max_size=25,
)


@given(LINES, st.randoms(use_true_random=False))
def test_the_order_of_the_rows_does_not_change_the_fingerprints(lines: list[list[str]], random: Any) -> None:
    shuffled = lines[:]
    random.shuffle(shuffled)
    first, second = read(FULL, *lines)[0], read(FULL, *shuffled)[0]
    assert len(first) == len({kept.fingerprint for kept in first}) == len(lines)
    assert {kept.fingerprint for kept in first} == {kept.fingerprint for kept in second}


@given(LINES)
def test_two_statements_with_whole_days_give_every_row_once(lines: list[list[str]]) -> None:
    """Statement 1 covers the first day, statement 2 both days."""
    lines = sorted(lines)
    first = [line for line in lines if line[0].startswith("01")]
    whole = read(FULL, *lines)[0]
    early = read(FULL, *first)[0] if first else []
    assert len({kept.fingerprint for kept in itertools.chain(early, whole)}) == len(lines)


# Warnings


def stored(source: StatementRow, **changes: Any) -> StoredRow:
    fields = ("booked_at", "amount", "direction", "sender_name", "note", "bank_reference", "fingerprint")
    return StoredRow(**{**{field: getattr(source, field) for field in fields}, **changes})


def test_the_same_transfer_from_other_columns_may_repeat() -> None:
    without_note = one("01/10/2026", "5.000", "Sami", "", "")
    assert may_repeat([without_note], [stored(row())])
    assert may_repeat([row(note="FT001", sender="")], [stored(row(reference="FT001"))])


def test_a_known_or_a_different_transfer_does_not_warn() -> None:
    assert not may_repeat([row()], [stored(row())])
    assert not may_repeat([row(note="")], [stored(row(amount="6.000"))])
    assert not may_repeat([row(note="")], [stored(row(day="02/10/2026"))])
    assert not may_repeat([row(note="")], [stored(row(amount="-5.000"))])
    assert not may_repeat([row(sender="Rami", note="")], [stored(row())])
    assert not may_repeat([], [stored(row())])


def test_a_day_that_is_not_over_or_lacks_a_stored_row_is_partial() -> None:
    rows = [row(), row(day="03/10/2026")]
    known = {kept.fingerprint for kept in rows}
    assert not is_partial_day(rows, set(), date(2026, 10, 4))
    assert not is_partial_day(rows, known, date(2026, 10, 4))
    assert is_partial_day(rows, set(), date(2026, 10, 3))
    assert is_partial_day(rows, {row(sender="Rami").fingerprint}, date(2026, 10, 4))
    assert not is_partial_day([row(reference="FT1")], {"other"}, date(2026, 10, 1))
