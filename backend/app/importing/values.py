"""Reads amounts and dates from the text of a cell. What is not certain is refused, never guessed."""

import re
import unicodedata
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from app.core.money import MAX_AMOUNT

DateFormat = Literal["DMY", "MDY", "YMD"]

AMMAN = ZoneInfo("Asia/Amman")

# Arabic-Indic and Persian digits, the Arabic decimal mark and comma, and the longer minus signs.
_SYMBOLS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫،−–", "01234567890123456789.,--")

_CURRENCY = r"(?:JOD|JD|د\. ?[أا]\.?|دينار(?: أردني)?)"
_CURRENCY_AROUND = re.compile(rf"^{_CURRENCY} ?| ?{_CURRENCY}$", re.IGNORECASE)
# "12,500" can mean 12.5 or 12500 dinars. Commas mean thousands only when there are two, or a decimal point follows.
# The Arabic thousands mark has one meaning.
_THOUSANDS = r"[1-9][0-9]{0,2}(?:(?:,[0-9]{3})+(?=\.)|(?:,[0-9]{3}){2,}|(?:٬[0-9]{3})+)"
_AMOUNT = re.compile(
    r"(?P<open>\()? ?(?P<sign>[+-])? ?"
    rf"(?P<number>(?:{_THOUSANDS}|[0-9]+)(?:\.[0-9]{{1,3}})?|\.[0-9]{{1,3}})"
    r" ?(?P<trailing>-)? ?(?P<close>\))?"
)

_DATE = re.compile(
    r"([0-9]{1,4})([/.-])([0-9]{1,2})\2([0-9]{1,4})"
    r"(?:(?: |T|, ?)([0-9]{1,2}):([0-9]{2})(?::([0-9]{2})(?:\.[0-9]+)?)?(?: ?(AM|PM|ص|م))?)?",
    re.IGNORECASE,
)


def parse_amount(text: str) -> Decimal:
    """Raises ValueError unless the text is exactly one amount with at most 3 decimals."""
    if any(character.isnumeric() and not character.isdecimal() for character in text):
        raise ValueError("not an ordinary digit")  # NFKC would turn 10² into 102
    text = unicodedata.normalize("NFKC", text).translate(_SYMBOLS).strip()
    found = _AMOUNT.fullmatch(_CURRENCY_AROUND.sub("", text))
    if not found or bool(found["open"]) != bool(found["close"]):
        raise ValueError("not an amount")
    if sum(bool(found[mark]) for mark in ("open", "sign", "trailing")) > 1:
        raise ValueError("more than one sign")
    value = Decimal(re.sub("[,٬]", "", found["number"]))
    if value > MAX_AMOUNT:
        raise ValueError("too large")
    negative = found["open"] or found["trailing"] or found["sign"] == "-"
    return -value if negative else value


def parse_date(text: str, date_format: DateFormat) -> datetime | None:
    """The moment in UTC. Statements use Jordan time; a date without a time is the start of that day."""
    found = _DATE.fullmatch(text.translate(_SYMBOLS))
    if not found:
        return None
    first, _, second, third, hours, minutes, seconds, half = found.groups()
    parts = dict(zip(date_format, (first, second, third), strict=True))
    if len(parts["Y"]) != 4 and (len(parts["Y"]) != 2 or date_format == "YMD"):
        return None
    year = int(parts["Y"]) + (2000 if len(parts["Y"]) == 2 else 0)
    hour = int(hours or 0)
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.upper() in ("PM", "م") else 0)
    if not 2000 <= year <= 2099:
        return None
    try:
        local = datetime(
            year,
            int(parts["M"]),
            int(parts["D"]),
            hour,
            int(minutes or 0),
            int(seconds or 0),
            tzinfo=AMMAN,
        )
    except ValueError:
        return None
    return local.astimezone(UTC)


def detect_date_format(values: Iterable[str]) -> DateFormat | None:
    """The only format the dates can have, or None if they allow several or contradict each other."""
    certain: set[DateFormat] = set()
    for value in values:
        fits = _possible_formats(value)
        if len(fits) == 1:
            certain.update(fits)
    return certain.pop() if len(certain) == 1 else None


def _possible_formats(value: str) -> list[DateFormat]:
    formats: tuple[DateFormat, ...] = ("DMY", "MDY", "YMD")
    fits = [date_format for date_format in formats if parse_date(value, date_format)]
    found = _DATE.fullmatch(value.translate(_SYMBOLS))
    # In 26/03/01 even the year can be first, so a year with 2 digits proves nothing.
    if found and len(found[1]) < 4 and len(found[4]) < 4:
        return []
    return fits
