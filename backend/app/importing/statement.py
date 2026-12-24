"""Turns mapped rows into transactions, each with the fingerprint that keeps money from being imported twice.

A fingerprint covers what identifies the row plus its count among equal rows of the file:

- With a bank reference (it has a digit other than 0): reference, day, amount and direction. Sender and note are
  left out, because banks cut or reword them. Day and amount are in, because some banks give one reference to several movements (a transfer and
  its fee, a standing order every month). Without them, the second movement would vanish as a "duplicate".
- Without one: date (with the time, if there is one), amount, direction, sender and note.

Equal rows always share a day, so their count does not depend on which other days the file covers.
"""

import hashlib
import json
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal

from app.core.money import format_money
from app.importing.files import MAX_CELL, MAX_ROWS, NO_VALUE, FileProblem, Row, too_many_rows
from app.importing.mapping import Mapping, direction_unclear
from app.importing.values import AMMAN, parse_amount, parse_date

Direction = Literal["in", "out"]
Reason = Literal[
    "bad_date",
    "bad_amount",
    "missing_amount",
    "zero_amount",
    "both_amounts",
    "direction_unclear",
    "text_too_long",
]

_BLANK_AMOUNTS = {"", "-", "--", "–", "—"}


@dataclass(frozen=True, slots=True)
class StatementRow:
    line: int
    booked_at: datetime
    amount: Decimal
    direction: Direction
    sender_name: str
    note: str
    bank_reference: str | None
    fingerprint: str

    @property
    def day(self) -> date:
        return self.booked_at.astimezone(AMMAN).date()


@dataclass(frozen=True, slots=True)
class BadRow:
    line: int
    reason: Reason


class _Bad(Exception):
    def __init__(self, reason: Reason) -> None:
        self.reason = reason


def interpret(rows: list[Row], mapping: Mapping) -> tuple[list[StatementRow], list[BadRow]]:
    """The transactions and the rows that are none. Raises FileProblem if the mapping cannot belong to the file."""
    if not mapping.fits(rows):
        raise _invalid_mapping("The file does not have these rows or columns.")
    check_row_count(rows, mapping.header_row)
    for row in rows[: mapping.header_row + 1]:
        if _is_transaction(row, mapping):
            raise _invalid_mapping("There is a transaction in or above the header row.")

    data = rows[mapping.header_row + 1 :]
    # Empty cells at the end of the header do not count, unless the user chose such a column.
    names = rows[mapping.header_row].cells
    header_width = max(
        mapping.last_column + 1, *(column for column, name in enumerate(names, start=1) if name), 0
    )
    # Some files end every data row with an extra separator, so the usual width counts too.
    usual_width = max(
        header_width, Counter(len(row.cells) for row in data).most_common(1)[0][0] if data else 0
    )

    valid: list[StatementRow] = []
    bad: list[BadRow] = []
    seen: Counter[str] = Counter()
    for row in data:
        try:
            if len(row.cells) > usual_width or any(row.cells[header_width:]):
                # An amount like 1,234.500 without quotes was split in two. Reading on would import 1 JOD.
                raise _Bad("bad_amount")
            valid.append(_read_row(row, mapping, seen))
        except _Bad as problem:
            bad.append(BadRow(row.line, problem.reason))
    return valid, bad


def check_row_count(rows: list[Row], header_row: int) -> None:
    if len(rows) - header_row - 1 > MAX_ROWS:
        raise too_many_rows()


def _invalid_mapping(message: str) -> FileProblem:
    return FileProblem("invalid_mapping", message)


def _is_transaction(row: Row, mapping: Mapping) -> bool:
    try:
        _read_row(row, mapping, Counter())
    except _Bad as problem:
        return problem.reason == "direction_unclear"
    return True


def _read_row(row: Row, mapping: Mapping, seen: Counter[str]) -> StatementRow:
    booked_at = parse_date(_cell(row, mapping.date), mapping.date_format)
    if booked_at is None:
        raise _Bad("bad_date")
    amount = _read_amount(row, mapping)
    direction: Direction = "in" if amount > 0 else "out"
    amount = abs(amount)
    # A formula without a stored value counts as an empty text. In a date or an amount it is an error.
    sender, note, reference = (
        "" if text == NO_VALUE else text
        for text in (_cell(row, column) for column in (mapping.sender, mapping.note, mapping.reference))
    )
    if max(len(sender), len(note), len(reference)) > MAX_CELL:
        raise _Bad("text_too_long")
    if not any(unicodedata.digit(character, 0) for character in reference):
        # "-", "000" or "TRANSFER" stands on many rows, so it cannot tell one transfer from another.
        reference = ""

    if reference:
        day = booked_at.astimezone(AMMAN).date().isoformat()
        identity = ["reference", _same(reference), day, format_money(amount), direction]
    else:
        moment = booked_at.astimezone(UTC).isoformat()
        identity = ["row", moment, format_money(amount), direction, _same(sender), _same(note)]
    key = json.dumps(identity, ensure_ascii=False)
    seen[key] += 1
    fingerprint = hashlib.sha256(json.dumps([key, seen[key]], ensure_ascii=False).encode()).hexdigest()
    return StatementRow(row.line, booked_at, amount, direction, sender, note, reference or None, fingerprint)


def _cell(row: Row, column: int | None) -> str:
    return row.cells[column] if column is not None and column < len(row.cells) else ""


def _same(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _read_amount(row: Row, mapping: Mapping) -> Decimal:
    """Positive for money in, negative for money out."""
    if mapping.amount_mode == "signed":
        amount = _amount(_cell(row, mapping.amount))
        if amount is None:
            raise _Bad("missing_amount")
        if direction_unclear(row, amount):
            raise _Bad("direction_unclear")
    else:
        credit, debit = _amount(_cell(row, mapping.credit)), _amount(_cell(row, mapping.debit))
        if credit is None and debit is None:
            raise _Bad("missing_amount")
        if credit and debit:
            raise _Bad("both_amounts")
        if credit and credit < 0:
            # A reversal or a mistake: not clearly money in, and not clearly money out.
            raise _Bad("bad_amount")
        # Some banks write a minus in the debit column as well.
        amount = credit or -abs(debit or Decimal(0))
    if not amount:
        raise _Bad("zero_amount")
    return amount


def _amount(text: str) -> Decimal | None:
    if text in _BLANK_AMOUNTS:
        return None
    try:
        return parse_amount(text)
    except ValueError:
        raise _Bad("bad_amount") from None


def edge_days(rows: list[StatementRow]) -> set[date]:
    """The first and last day of the rows without a bank reference."""
    days = [row.day for row in rows if row.bank_reference is None]
    return {min(days), max(days)} if days else set()


def is_partial_day(rows: list[StatementRow], stored: set[str], today: date) -> bool:
    """Whether the file seems to start or end in the middle of a day.

    Dates alone cannot show it. The signs are a last day that is not over yet, or a row that an earlier import
    brought for the first or last day and that this file lacks. `stored` holds the fingerprints of those rows.
    """
    days = edge_days(rows)
    return bool(days) and (max(days) >= today or not stored <= {row.fingerprint for row in rows})


@dataclass(frozen=True, slots=True)
class StoredRow:
    booked_at: datetime
    amount: Decimal
    direction: str
    sender_name: str
    note: str
    bank_reference: str | None
    fingerprint: str


def may_repeat(rows: list[StatementRow], stored: list[StoredRow]) -> bool:
    """Whether a new row looks like a transfer that an earlier import brought with other columns.

    Other columns give other fingerprints, so such a transfer would be stored twice. Stored rows that this file also
    has under the same fingerprint are recognised as duplicates already and say nothing here.
    """

    def traces(row: StatementRow | StoredRow) -> set[tuple[date, Decimal, str, str]]:
        day = row.booked_at.astimezone(AMMAN).date()
        texts = {_same(text) for text in (row.sender_name, row.note, row.bank_reference or "")} - {""}
        return {(day, row.amount, row.direction, text) for text in texts}

    in_file = {row.fingerprint for row in rows}
    known = {row.fingerprint for row in stored}
    earlier = {trace for row in stored if row.fingerprint not in in_file for trace in traces(row)}
    return any(not earlier.isdisjoint(traces(row)) for row in rows if row.fingerprint not in known)
