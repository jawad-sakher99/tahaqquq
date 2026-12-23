"""Five invented statement layouts. None of them copies a real bank."""

import csv
import io
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from openpyxl import Workbook

from bank_sim.generate import AMMAN, ARABIC_DIGITS, Transaction

type Cell = str | Decimal | datetime
type Row = list[Cell]

LATIN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
FIXED_TIME = datetime(2026, 1, 1)  # noqa: DTZ001 - Excel files have no time zone


@dataclass(frozen=True)
class Layout:
    description: str
    extension: str
    header: list[str]
    row: Callable[[Transaction], Row]
    encode: Callable[[list[Row]], bytes]
    titles: tuple[str, ...] = ()

    @property
    def first_line(self) -> int:
        """The line number of the first transaction, counted from 1."""
        return len(self.titles) + 2

    def render(self, transactions: tuple[Transaction, ...]) -> bytes:
        rows: list[Row] = [[title] for title in self.titles]
        return self.encode([*rows, [*self.header], *(self.row(t) for t in transactions)])


def _signed(transaction: Transaction) -> Decimal:
    return transaction.amount if transaction.direction == "in" else -transaction.amount


def _credit_debit(transaction: Transaction, spec: str) -> tuple[str, str]:
    amount = format(transaction.amount, spec)
    return (amount, "") if transaction.direction == "in" else ("", amount)


def _date(transaction: Transaction, pattern: str) -> str:
    return transaction.booked_at.astimezone(AMMAN).strftime(pattern)


def _text(encoding: str, delimiter: str) -> Callable[[list[Row]], bytes]:
    def encode(rows: list[Row]) -> bytes:
        out = io.StringIO(newline="")
        csv.writer(out, delimiter=delimiter).writerows(rows)
        # A bank system prints "?" for a letter its old encoding does not have.
        return out.getvalue().encode(encoding, errors="replace")

    return encode


def _xlsx(sheet_name: str, *, right_to_left: bool = False) -> Callable[[list[Row]], bytes]:
    def encode(rows: list[Row]) -> bytes:
        workbook = Workbook()
        workbook.properties.created = FIXED_TIME
        sheet = workbook.active
        if sheet is None:
            raise RuntimeError("a new workbook has no sheet")
        sheet.title = sheet_name
        sheet.sheet_view.rightToLeft = right_to_left
        for row in rows:
            sheet.append(row)
        out = io.BytesIO()
        workbook.save(out)
        return _without_clock(out.getvalue())

    return encode


def _without_clock(content: bytes) -> bytes:
    """openpyxl writes the current time into the file. The same seed must give the same bytes."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>2026-01-01T00:00:00Z", data)
            info = zipfile.ZipInfo(name)
            info.create_system = 0
            target.writestr(info, data, zipfile.ZIP_DEFLATED)
    return out.getvalue()


LAYOUTS = {
    1: Layout(
        "UTF-8 CSV, English, one signed amount",
        "csv",
        ["Date", "Reference", "Counterparty", "Details", "Amount"],
        lambda t: [
            _date(t, "%Y-%m-%d %H:%M"),
            t.bank_reference,
            t.sender_name,
            t.note,
            f"{_signed(t):.3f}",
        ],
        _text("utf-8", ","),
    ),
    2: Layout(
        "Windows-1256 CSV, Arabic, semicolons, credit and debit",
        "csv",
        ["التاريخ", "رقم الحركة", "الاسم", "البيان", "دائن", "مدين"],
        lambda t: [
            _date(t, "%d/%m/%Y"),
            t.bank_reference,
            t.sender_name,
            # Windows-1256 has no Arabic-Indic digits.
            t.note.translate(LATIN_DIGITS),
            *_credit_debit(t, ".3f"),
        ],
        _text("cp1256", ";"),
    ),
    3: Layout(
        "Excel, English, title rows, thousands separators",
        "xlsx",
        ["Booking date", "Transaction no.", "Name", "Narrative", "Credit (JOD)", "Debit (JOD)"],
        lambda t: [
            _date(t, "%d/%m/%Y"),
            t.bank_reference,
            t.sender_name,
            t.note,
            *_credit_debit(t, ",.3f"),
        ],
        _xlsx("Statement"),
        titles=("Sample Bank (invented)", "Account statement", "Currency: JOD"),
    ),
    4: Layout(
        "UTF-16 text, Arabic, tabs, Arabic-Indic digits",
        "txt",
        ["تاريخ القيد", "المرجع", "المرسل", "الملاحظات", "المبلغ"],
        lambda t: [
            _date(t, "%Y/%m/%d").translate(ARABIC_DIGITS),
            t.bank_reference,
            t.sender_name,
            t.note,
            f"{_signed(t):.3f}".translate(ARABIC_DIGITS),
        ],
        # The mark is written by hand because "utf-16" follows the byte order of the computer.
        lambda rows: b"\xff\xfe" + _text("utf-16-le", "\t")(rows),
    ),
    5: Layout(
        "Excel, Arabic, real date and number cells, no bank reference",
        "xlsx",
        ["التاريخ", "اسم المحول", "تفاصيل الحوالة", "القيمة"],
        lambda t: [
            t.booked_at.astimezone(AMMAN).replace(hour=0, minute=0, tzinfo=None),
            t.sender_name,
            t.note,
            _signed(t),
        ],
        _xlsx("كشف", right_to_left=True),
    ),
}
