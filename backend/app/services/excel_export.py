"""The reports as Excel files, in English or Arabic."""

from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Literal

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.services.reports import CollectionReport, Reconciliation

Language = Literal["en", "ar"]
Value = str | int | Decimal | None

_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
_BOLD = Font(bold=True)

_TEXT: dict[Language, dict[str, str]] = {
    "en": {
        "payers": "Payers",
        "collection": "Collection",
        "alias": "CliQ alias",
        "currency": "Amounts are in Jordanian dinars (JOD)",
        "name": "Payer",
        "reference": "Code",
        "due": "Due",
        "paid": "Paid",
        "remaining": "Remaining",
        "status": "Status",
        "says_paid": "Payer says they paid",
        "yes": "Yes",
        "unpaid": "Unpaid",
        "partial": "Partly paid",
        "paid_status": "Paid",
        "overpaid": "Overpaid",
        "refunded": "Refunded",
        "cancelled": "Cancelled",
        "total_expected": "Expected",
        "total_collected": "Collected",
        "total_outstanding": "Outstanding",
        "total_overpaid": "Overpaid",
        "total_refunded": "Refunded",
        "total_paid_on_cancelled": "Paid on cancelled requests",
        "reconciliation": "Reconciliation",
        "from": "From",
        "to": "To",
        "start": "First imported transfer",
        "end": "Last imported transfer",
        "item": "Item",
        "transfers": "Transfers",
        "amount": "Amount",
        "on_cancelled": "Of which on cancelled requests",
        "incoming": "Money in",
        "partly_allocated": "Rest of partly matched transfers",
        "in_review": "Waiting for review",
        "unmatched": "Matches nobody",
        "dismissed": "Dismissed",
        "explained": "Total explained",
        "difference": "Difference",
        "outgoing": "Money out",
    },
    "ar": {
        "payers": "الدافعون",
        "collection": "التحصيل",
        "alias": "اسم كليك المستعار",
        "currency": "المبالغ بالدينار الأردني",
        "name": "الدافع",
        "reference": "الرمز",
        "due": "المطلوب",
        "paid": "المدفوع",
        "remaining": "المتبقي",
        "status": "الحالة",
        "says_paid": "يقول الدافع إنه دفع",
        "yes": "نعم",
        "unpaid": "غير مدفوع",
        "partial": "مدفوع جزئيًا",
        "paid_status": "مدفوع",
        "overpaid": "مدفوع بزيادة",
        "refunded": "مُسترد",
        "cancelled": "ملغى",
        "total_expected": "المتوقع",
        "total_collected": "المحصّل",
        "total_outstanding": "المتبقي",
        "total_overpaid": "الزيادة",
        "total_refunded": "المُسترد",
        "total_paid_on_cancelled": "المدفوع على طلبات ملغاة",
        "reconciliation": "المطابقة",
        "from": "من",
        "to": "إلى",
        "start": "أول حوالة مستوردة",
        "end": "آخر حوالة مستوردة",
        "item": "البند",
        "transfers": "عدد الحوالات",
        "amount": "المبلغ",
        "on_cancelled": "منه على طلبات ملغاة",
        "incoming": "المبالغ الواردة",
        "partly_allocated": "باقي الحوالات المطابقة جزئيًا",
        "in_review": "بانتظار المراجعة",
        "unmatched": "لا تطابق أحدًا",
        "dismissed": "مستبعدة",
        "explained": "مجموع ما تم تفسيره",
        "difference": "الفرق",
        "outgoing": "المبالغ الصادرة",
    },
}


class _Sheet:
    def __init__(self, title: str, language: Language, widths: Sequence[int]) -> None:
        self._workbook = Workbook(write_only=True)
        self._sheet = self._workbook.create_sheet(title)
        # In write-only mode these must be set before the first row.
        self._sheet.sheet_view.rightToLeft = language == "ar"
        for index, width in enumerate(widths, 1):
            self._sheet.column_dimensions[get_column_letter(index)].width = width

    def _cell(self, value: str | int | Decimal, bold: bool) -> Cell:
        cell = WriteOnlyCell(self._sheet)
        if isinstance(value, str):
            text = ILLEGAL_CHARACTERS_RE.sub("", value)
            # A payer can type a formula as their name. The quote keeps it text even if the file is saved as CSV.
            cell.value = f"'{text}" if text.startswith(_FORMULA_STARTS) else text
            # Without this, openpyxl turns names such as "#N/A" into error cells.
            cell.data_type = "s"
        else:
            cell.value = value
            if isinstance(value, Decimal):
                cell.number_format = "#,##0.000"
        if bold:
            cell.font = _BOLD
        return cell

    def row(self, *values: Value, bold: bool = False) -> None:
        self._sheet.append([None if value is None else self._cell(value, bold) for value in values])

    def rows(self, rows: Iterable[Sequence[Value]]) -> None:
        for row in rows:
            self.row(*row)

    def save(self) -> bytes:
        buffer = BytesIO()
        self._workbook.save(buffer)
        return buffer.getvalue()


def collection_workbook(report: CollectionReport, language: Language) -> bytes:
    text = _TEXT[language]
    sheet = _Sheet(text["payers"], language, (32, 14, 14, 14, 14, 18, 24))
    sheet.row(text["collection"], report.title, bold=True)
    sheet.row(text["alias"], report.cliq_alias)
    sheet.row(text["currency"])
    sheet.row()
    totals = report.totals
    sheet.rows(
        [
            (text["total_expected"], totals.expected),
            (text["total_collected"], totals.collected),
            (text["total_outstanding"], totals.outstanding),
            (text["total_overpaid"], totals.overpaid),
            (text["total_refunded"], totals.refunded),
            (text["total_paid_on_cancelled"], totals.paid_on_cancelled),
        ]
    )
    sheet.row()
    headers = ("name", "reference", "due", "paid", "remaining", "status", "says_paid")
    sheet.row(*(text[header] for header in headers), bold=True)
    sheet.rows(
        (
            item.payer_name,
            item.reference,
            item.amount_due,
            item.paid,
            item.remaining,
            text["paid_status" if item.status == "paid" else item.status],
            text["yes"] if item.claimed_at else None,
        )
        for item in report.items
    )
    return sheet.save()


def reconciliation_workbook(
    report: Reconciliation, first_day: date | None, last_day: date | None, language: Language
) -> bytes:
    text = _TEXT[language]
    sheet = _Sheet(text["reconciliation"], language, (40, 26, 18, 32))
    sheet.row(text["reconciliation"], bold=True)
    sheet.row(text["from"], first_day.isoformat() if first_day else text["start"])
    sheet.row(text["to"], last_day.isoformat() if last_day else text["end"])
    sheet.row(text["currency"])
    sheet.row()
    sheet.row(text["item"], text["transfers"], text["amount"], text["on_cancelled"], bold=True)
    sheet.row(text["incoming"], report.incoming.count, report.incoming.amount, bold=True)
    sheet.rows((part.title, part.count, part.amount, part.on_cancelled) for part in report.allocated)
    sheet.rows(
        [
            (text["partly_allocated"], report.partly_allocated.count, report.partly_allocated.amount),
            (text["in_review"], report.in_review.count, report.in_review.amount),
            (text["unmatched"], report.unmatched.count, report.unmatched.amount),
            (text["dismissed"], report.dismissed.count, report.dismissed.amount),
        ]
    )
    sheet.row(text["explained"], None, report.explained, bold=True)
    sheet.row(text["difference"], None, report.difference, bold=True)
    sheet.row()
    sheet.row(text["outgoing"], report.outgoing.count, report.outgoing.amount)
    return sheet.save()
