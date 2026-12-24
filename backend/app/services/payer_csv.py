"""Reads the organiser's list of payers. Pure: bytes and price options in, checked rows out."""

import csv
import io
import re
import unicodedata
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal

from email_validator import EmailNotValidError, validate_email

from app.core.errors import AppError
from app.core.money import MAX_AMOUNT
from app.models import PriceOption

MAX_BYTES = 1_000_000
MAX_ROWS = 5_000
MAX_NAME_LENGTH = 200

_WESTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
# Spaces, punctuation and the invisible direction marks that phones copied from an Arabic page carry.
_PHONE_FILLER = re.compile(r"[\s().\-\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_JORDAN_PHONE = re.compile(r"(?:\+?962)?0?(7[0-9]{8}|[2356][0-9]{7})")
_FOREIGN_PHONE = re.compile(r"\+(?!962)[1-9][0-9]{7,14}")
# A comma is accepted only when a decimal point follows: "12,500" can mean 12.5 or 12500 dinars.
_AMOUNT = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+(?=\.))(?:\.[0-9]{1,3})?")

_HEADERS = {
    "payer_name": "name, payer, payer name, full name, الاسم, اسم, الاسم الكامل, اسم الدافع",
    "phone": "phone, mobile, phone number, mobile number, tel, telephone, "
    "الهاتف, هاتف, رقم الهاتف, الجوال, رقم الجوال, الموبايل, موبايل, رقم الموبايل, الخلوي, رقم الخلوي",
    "email": "email, e-mail, email address, البريد, البريد الإلكتروني, الإيميل, إيميل",
    "amount": "amount, amount due, amount jod, price, المبلغ, مبلغ, المبلغ المطلوب, السعر, القيمة",
    "price_option": "price option, option, label, خيار السعر, الخيار, الفئة",
}


@dataclass(frozen=True)
class PayerRow:
    payer_name: str
    phone: str | None
    email: str | None
    amount_due: Decimal
    price_option_id: uuid.UUID | None


@dataclass(frozen=True)
class PayerFile:
    rows: list[PayerRow]
    ignored_columns: list[str]


def western_digits(text: str) -> str:
    return text.translate(_WESTERN_DIGITS)


def clean_name(text: str) -> str:
    """Raises ValueError with a stable reason code."""
    name = " ".join(text.split())
    categories = {unicodedata.category(character) for character in name}
    if categories <= {"Cf", "Zs"}:  # empty, or only invisible marks
        raise ValueError("name_missing")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError("name_too_long")
    if categories & {"Cc", "Cs"}:  # PostgreSQL stores neither NUL nor half a surrogate pair
        raise ValueError("name_invalid")
    return name


def normalise_phone(text: str) -> str:
    """E.164. A number without a country code is Jordanian. Raises ValueError with a stable reason code."""
    phone = _PHONE_FILLER.sub("", western_digits(text))
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    if national := _JORDAN_PHONE.fullmatch(phone):
        return f"+962{national[1]}"
    if _FOREIGN_PHONE.fullmatch(phone):
        return phone
    raise ValueError("phone_invalid")


def _parse_email(text: str) -> str:
    try:
        return validate_email(text, check_deliverability=False).normalized
    except EmailNotValidError:
        raise ValueError("email_invalid") from None


def _parse_amount(text: str) -> Decimal:
    text = western_digits(text).replace("٫", ".").replace("٬", ",")
    if not _AMOUNT.fullmatch(text):
        raise ValueError("amount_invalid")
    amount = Decimal(text.replace(",", ""))
    if not 0 < amount <= MAX_AMOUNT:
        raise ValueError("amount_invalid")
    return amount


def _key(text: str) -> str:
    """Headers and labels are typed by hand: ignore case, spacing and the hamza on alef."""
    return " ".join(re.sub("[أإآ]", "ا", text.casefold()).replace("_", " ").split())


_FIELD_OF_HEADER = {_key(name): field for field, names in _HEADERS.items() for name in names.split(",")}


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1256")  # What Excel writes on an Arabic Windows.


def _records(text: str) -> Iterator[tuple[int, list[str]]]:
    """(line the record starts on, cells), without the empty records."""
    first_line = text.lstrip().partition("\n")[0]
    delimiter = max(",;\t", key=first_line.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    line = 1
    try:
        for cells in reader:
            cells = [cell.strip() for cell in cells]
            if any(cells):
                yield line, cells
            line = reader.line_num + 1
    except csv.Error:
        raise AppError(
            422, "payer_file_unreadable", "The file is not a valid CSV file.", {"line": line}
        ) from None


def _read_header(cells: list[str]) -> tuple[list[str | None], list[str]]:
    fields = [_FIELD_OF_HEADER.get(_key(cell)) for cell in cells]
    known = [field for field in fields if field]
    if "payer_name" not in known or not {"amount", "price_option"} & set(known):
        raise AppError(422, "payer_file_header", "The first row needs a name and an amount or price option.")
    if len(known) != len(set(known)):
        raise AppError(422, "payer_file_repeated_column", "Two columns hold the same kind of value.")
    return fields, [cell for cell, field in zip(cells, fields, strict=True) if cell and not field]


def parse_payers(content: bytes, options: Iterable[PriceOption]) -> PayerFile:
    """All or nothing: one bad line refuses the file, and the error lists every bad line with its reasons."""
    if len(content) > MAX_BYTES:
        raise AppError(413, "payer_file_too_large", "The file is larger than 1 MB.")
    records = _records(_decode(content))
    header = next(records, None)
    if header is None:
        raise AppError(422, "payer_file_empty", "The file has no payers.")
    fields, ignored_columns = _read_header(header[1])

    by_label: dict[str, PriceOption | None] = {}
    for option in options:
        label = _key(option.label)
        # Two options with one label: nobody can tell which was meant.
        by_label[label] = None if label in by_label else option

    rows: list[PayerRow] = []
    bad_lines: list[dict[str, object]] = []
    for count, (line, cells) in enumerate(records, start=1):
        if count > MAX_ROWS:
            raise AppError(422, "payer_file_too_many_rows", "The file has more than 5,000 payers.")
        row = _parse_row(fields, cells, by_label)
        if isinstance(row, PayerRow):
            rows.append(row)
        else:
            bad_lines.append({"line": line, "reasons": row})
    if bad_lines:
        raise AppError(422, "payer_file_bad_lines", "Some lines are not valid. Nothing was added.", bad_lines)
    if not rows:
        raise AppError(422, "payer_file_empty", "The file has no payers.")
    return PayerFile(rows, ignored_columns)


def _parse_row(
    fields: list[str | None], cells: list[str], by_label: dict[str, PriceOption | None]
) -> PayerRow | list[str]:
    """The checked row, or every reason it is refused."""
    # Usually an unquoted comma inside a value, which would move the amount into another column.
    if any(cells[len(fields) :]):
        return ["too_many_values"]
    values = {field: cell for field, cell in zip(fields, cells, strict=False) if field and cell}
    reasons: list[str] = []
    name, phone, email, amount, option = "", None, None, None, None
    try:
        name = clean_name(values.get("payer_name", ""))
    except ValueError as error:
        reasons.append(str(error))
    try:
        phone = normalise_phone(values["phone"]) if "phone" in values else None
    except ValueError as error:
        reasons.append(str(error))
    try:
        email = _parse_email(values["email"]) if "email" in values else None
    except ValueError as error:
        reasons.append(str(error))
    if "price_option" in values:
        option = by_label.get(_key(values["price_option"]))
        if option is None:
            reasons.append("price_option_unknown")
    if "amount" in values:
        try:
            amount = _parse_amount(values["amount"])
        except ValueError as error:
            # The amount column may hold a price option's label instead.
            labelled = by_label.get(_key(values["amount"])) if "price_option" not in values else None
            if labelled:
                option, amount = labelled, labelled.amount
            else:
                reasons.append(str(error))
    elif option:
        amount = option.amount
    elif "price_option" not in values:
        reasons.append("amount_missing")
    if reasons or amount is None:
        return reasons
    return PayerRow(name, phone, email, amount, option.id if option else None)
