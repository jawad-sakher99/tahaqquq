"""Which column holds what: the mapping itself, and a first suggestion from the header names."""

import hashlib
import json
import re
import unicodedata
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.importing.files import HEADER_ROWS, MAX_COLUMNS, FileProblem, Row, read_sheets
from app.importing.values import DateFormat, detect_date_format, parse_amount

Column = Annotated[int, Field(ge=0, lt=MAX_COLUMNS)]


class Mapping(BaseModel):
    """Rows and columns count from 0. Rows are counted without the blank ones, as the upload returned them."""

    model_config = ConfigDict(extra="forbid")

    header_row: Annotated[int, Field(ge=0, lt=HEADER_ROWS)]
    date: Column
    date_format: DateFormat
    amount_mode: Literal["signed", "split"]
    amount: Column | None = None
    credit: Column | None = None
    debit: Column | None = None
    sender: Column | None = None
    note: Column | None = None
    reference: Column | None = None

    @model_validator(mode="after")
    def check_columns(self) -> Self:
        # Columns of the other mode are cleared, so equal mappings compare as equal.
        if self.amount_mode == "signed":
            self.credit = self.debit = None
            needed = [self.date, self.amount]
        else:
            self.amount = None
            needed = [self.date, self.credit, self.debit]
        if None in needed:
            raise ValueError("choose the date and amount columns")
        used = [*needed, *(c for c in (self.sender, self.note, self.reference) if c is not None)]
        if len(set(used)) != len(used):
            raise ValueError("a column can have one meaning only")
        return self

    @property
    def last_column(self) -> int:
        columns = (self.date, self.amount, self.credit, self.debit, self.sender, self.note, self.reference)
        return max(column for column in columns if column is not None)

    def fits(self, rows: list[Row]) -> bool:
        return self.header_row < len(rows) and self.last_column < max(len(row.cells) for row in rows)


# In order of preference: a statement can have both a booking date and a value date.
_HEADERS = {
    "date": (
        "booking date", "transaction date", "posting date", "date", "date time", "date and time", "value date",
        "تاريخ القيد", "تاريخ الحركة", "تاريخ العملية", "تاريخ المعاملة", "التاريخ", "تاريخ", "التاريخ والوقت",
        "تاريخ القيمة", "تاريخ الحق",
    ),
    "amount": (
        "amount", "transaction amount", "signed amount", "المبلغ", "مبلغ", "مبلغ الحركة", "مبلغ العملية",
        "قيمة الحركة", "قيمة العملية", "القيمة",
    ),
    "credit": (
        "credit", "credit amount", "credits", "deposit", "deposits", "paid in", "money in",
        "دائن", "الدائن", "المبلغ الدائن", "ايداع", "الايداع", "ايداعات", "الايداعات", "وارد",
    ),
    "debit": (
        "debit", "debit amount", "debits", "withdrawal", "withdrawals", "paid out", "money out",
        "مدين", "المدين", "المبلغ المدين", "سحب", "السحب", "سحوبات", "السحوبات", "صادر",
    ),
    "sender": (
        "sender", "sender name", "counterparty", "counterparty name", "payer", "payer name", "from", "name",
        "المرسل", "اسم المرسل", "المحول", "اسم المحول", "الدافع", "اسم الدافع", "الاسم", "اسم",
    ),
    "note": (
        "note", "notes", "narrative", "description", "details", "transaction details", "remarks", "memo", "purpose",
        "البيان", "بيان", "الوصف", "وصف", "التفاصيل", "تفاصيل", "تفاصيل الحركة", "تفاصيل الحوالة", "الملاحظات",
        "ملاحظات", "ملاحظة", "الشرح", "الغرض", "الغرض من الحوالة",
    ),
    "reference": (
        "bank reference", "reference", "reference no", "reference number", "ref", "ref no", "transaction reference",
        "transaction no", "transaction number", "transaction id", "المرجع", "مرجع", "رقم المرجع", "الرقم المرجعي",
        "رقم الحركة", "رقم العملية", "رقم المعاملة", "رقم الحوالة", "مرجع الحركة",
    ),
}  # fmt: skip


def _name(header: str) -> str:
    """One spelling for headers that differ only in case, punctuation, alef forms or the dinar."""
    letters = unicodedata.normalize("NFKD", header).casefold().translate(str.maketrans("ىة", "يه", "ـ"))
    letters = "".join(c for c in letters if not unicodedata.combining(c))
    words = re.sub(r"[\W_]+", " ", letters).split()
    return " ".join(word for word in words if word not in ("jod", "jd", "دينار", "بالدينار"))


_RANKS = {field: {_name(h): rank for rank, h in enumerate(names)} for field, names in _HEADERS.items()}

_DEBIT_MARKS = {"dr", "d", "db", "خصم", *_RANKS["debit"]}
_LONGEST_MARK = max(map(len, _DEBIT_MARKS)) + 5  # room for dots and spaces


def direction_unclear(row: Row, amount: Decimal) -> bool:
    """Whether another cell says "money out" while the amount has no minus sign."""
    return amount > 0 and any(
        # The first two only save time: most cells are dates, numbers and long texts.
        len(cell) <= _LONGEST_MARK and not cell[:1].isdigit() and _name(cell) in _DEBIT_MARKS
        for cell in row.cells
    )


def _named_columns(row: Row) -> dict[str, int]:
    """The best column for each field, or nothing if the row cannot be the header."""
    names = [_name(cell) for cell in row.cells]
    columns = {}
    for field, ranks in _RANKS.items():
        known = [(ranks[name], column) for column, name in enumerate(names) if name in ranks]
        if known:
            columns[field] = min(known)[1]
    has_amount = "amount" in columns or ("credit" in columns and "debit" in columns)
    return columns if "date" in columns and has_amount else {}


def _find_header(rows: list[Row]) -> tuple[int, dict[str, int]] | None:
    found = [(index, _named_columns(row)) for index, row in enumerate(rows[:HEADER_ROWS])]
    index, columns = max(found, key=lambda item: len(item[1]))
    return (index, columns) if columns else None


def read_statement(content: bytes) -> list[Row]:
    """The rows of the sheet that holds the statement. Raises FileProblem."""
    sheets = read_sheets(content)
    candidates = [rows for rows in sheets if _find_header(rows)] or sheets
    if len(candidates) > 1:
        # Taking the first one would leave out the money on the others.
        raise FileProblem("several_sheets", "More than one sheet could be the statement.")
    return candidates[0]


def suggest_mapping(rows: list[Row]) -> tuple[Mapping | None, bool]:
    """The suggestion, and whether a person must choose the date format."""
    header = _find_header(rows)
    if header is None:
        return None, True
    index, columns = header
    date_format = date_format_of(rows, index, columns["date"])
    split = "credit" in columns and "debit" in columns
    if not split and _has_unclear_direction(rows[index + 1 :], columns["amount"]):
        return None, True
    mapping = Mapping(
        header_row=index,
        # Only a placeholder when it is None, because the second value then says that a person must choose.
        date_format=date_format or "DMY",
        amount_mode="split" if split else "signed",
        **columns,
    )
    return mapping, date_format is None


def _has_unclear_direction(rows: list[Row], column: int) -> bool:
    for row in rows:
        try:
            if column < len(row.cells) and direction_unclear(row, parse_amount(row.cells[column])):
                return True
        except ValueError:
            continue
    return False


def date_format_of(rows: list[Row], header_row: int, column: int) -> DateFormat | None:
    return detect_date_format(row.cells[column] for row in rows[header_row + 1 :] if column < len(row.cells))


def header_signature(row: Row) -> str:
    """Identifies a layout. The currency is part of it, unlike in `_name`: "Amount (USD)" is another layout."""
    names = [unicodedata.normalize("NFKC", cell).casefold() for cell in row.cells]
    while names and not names[-1]:
        names.pop()
    return hashlib.sha256(json.dumps(names, ensure_ascii=False).encode()).hexdigest()
