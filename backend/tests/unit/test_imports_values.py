import contextlib
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from app.importing.values import AMMAN, DateFormat, detect_date_format, parse_amount, parse_date

ARABIC = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
PERSIAN = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
AMOUNTS = st.integers(1, 999_999_999_999).map(lambda fils: Decimal(fils).scaleb(-3))


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("15", "15"),
        ("15.5", "15.5"),
        ("0.001", "0.001"),
        (".500", "0.5"),
        ("1,234.500", "1234.5"),
        ("1,234,567.891", "1234567.891"),
        ("1,234,567", "1234567"),
        ("١٢٬٥٠٠", "12500"),
        ("999999999.999", "999999999.999"),
        ("١٬٢٣٤٫٥٠٠", "1234.5"),
        ("۱٬۲۳۴٫۵۰۰", "1234.5"),
        ("１５.５００", "15.5"),
        ("+15.000", "15"),
        ("15.000 JOD", "15"),
        ("JOD 15.000", "15"),
        ("15.000 jd", "15"),
        ("15.000 د.أ", "15"),
        ("15.000 د.ا.", "15"),
        ("15.000 دينار", "15"),
        ("15.000 دينار أردني", "15"),
        ("-15.000 JOD", "-15"),
        ("(15.000)", "-15"),
        ("15.000-", "-15"),
    ],
)
def test_an_amount_is_read_exactly(text: str, value: str) -> None:
    assert parse_amount(text) == Decimal(value)


@pytest.mark.parametrize("minus", ["-", "\u2212", "\u2013", "\u2014", "\u2010", "\u2011", "\uff0d", "\ufe63"])
def test_no_kind_of_minus_sign_turns_money_out_into_money_in(minus: str) -> None:
    for text in (f"{minus}15.000", f"{minus} 15.000", f"15.000{minus}"):
        with contextlib.suppress(ValueError):  # a bad row is safe
            assert parse_amount(text) == Decimal(-15), repr(text)


@pytest.mark.parametrize(
    "text",
    [
        *("", "-", "abc", "15.0001", "1.234.567", "1.234,500", "12,34", "1,2345", "12,34.5", "1 234.500"),
        *("1'234.500", "1e3", "1E+03", "0x10", "Infinity", "NaN", "1_000", "15 USD", "$15", "€15", "15 ILS"),
        *("--15", "-15-", "(-15)", "(15", "15)", "+-15", "+15-", "15.", "1000000000", "9" * 5000, "15 20"),
        *("#FORMULA!", "#VALUE!", "=15", "15%", "15.000 CR", "15.000 DR", "2026-10-01", "10\u200b5", "10½"),
    ],
)
def test_what_is_not_certainly_one_amount_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        parse_amount(text)


@pytest.mark.parametrize("text", ["0,500", "٠,٥٠٠", "0،500", "000,015", "٠٬٥٠٠", "0,500.000", "0,500,000"])
def test_a_decimal_comma_after_a_zero_is_not_read_as_thousands(text: str) -> None:
    with pytest.raises(ValueError):
        parse_amount(text)


@pytest.mark.parametrize("text", ["12,500", "١٢,٥٠٠", "12،500", "JOD 7,500"])
def test_a_comma_that_can_mean_two_amounts_is_refused(text: str) -> None:
    """DECISIONS.md refuses it in a payer list. JOD has 3 decimals, so a statement has the same doubt."""
    with pytest.raises(ValueError):
        parse_amount(text)


@pytest.mark.parametrize("text", ["10²", "10₂", "1⁰", "①5", "1㉑"])
def test_a_raised_digit_is_not_an_ordinary_digit(text: str) -> None:
    with pytest.raises(ValueError):
        parse_amount(text)


def _with_comma_decimals(text: str) -> str:
    return text.translate(str.maketrans(",.", ".,"))


@given(
    amount=AMOUNTS,
    thousands=st.booleans(),
    decimal_comma=st.booleans(),
    digits=st.sampled_from([{}, ARABIC, PERSIAN]),
    negative=st.sampled_from(["{}", "-{}", "{}-", "({})", "\u2212{}"]),
    currency=st.sampled_from(["{}", "{} JOD", "JD {}", "{} دينار"]),
)
@example(Decimal("1.000"), False, True, {}, "{}", "{}")
def test_an_amount_is_read_as_written_or_refused(
    amount: Decimal,
    thousands: bool,
    decimal_comma: bool,
    digits: dict[int, int],
    negative: str,
    currency: str,
) -> None:
    text = f"{amount:,.3f}" if thousands else f"{amount:.3f}"
    if decimal_comma:
        text = _with_comma_decimals(text)
    text = currency.format(negative.format(text.translate(digits)))
    expected = amount if negative == "{}" else -amount
    try:
        found = parse_amount(text)
    except ValueError:
        # The ordinary spelling must not end as a bad row. The others may.
        assert decimal_comma or currency != "{}" or negative != "{}"
        return
    assert found == expected, text


@given(st.text(alphabet="0123456789٠١٢٣,.٫٬-−()+ JOD", max_size=14))
def test_any_text_gives_an_amount_with_the_same_digits_or_an_error(text: str) -> None:
    try:
        found = parse_amount(text)
    except ValueError:
        return
    written = "".join(c for c in text.translate(str.maketrans("٠١٢٣", "0123")) if c.isdigit())
    assert "".join(c for c in f"{abs(found):f}" if c.isdigit()).lstrip("0") == written.lstrip("0")


@pytest.mark.parametrize(
    ("text", "date_format", "local"),
    [
        ("03/10/2026", "DMY", (2026, 10, 3)),
        ("03/10/2026", "MDY", (2026, 3, 10)),
        ("2026/10/03", "YMD", (2026, 10, 3)),
        ("2026-10-03", "YMD", (2026, 10, 3)),
        ("3.10.2026", "DMY", (2026, 10, 3)),
        ("3-10-26", "DMY", (2026, 10, 3)),
        ("٠٣/١٠/٢٠٢٦", "DMY", (2026, 10, 3)),
        ("۲۰۲۶/۱۰/۰۳", "YMD", (2026, 10, 3)),
        ("2026-10-03 14:05", "YMD", (2026, 10, 3, 14, 5)),
        ("2026-10-03T14:05:09", "YMD", (2026, 10, 3, 14, 5, 9)),
        ("2026-10-03 14:05:09.123", "YMD", (2026, 10, 3, 14, 5, 9)),
        ("03/10/2026 2:05 PM", "DMY", (2026, 10, 3, 14, 5)),
        ("03/10/2026 12:05 AM", "DMY", (2026, 10, 3, 0, 5)),
        ("03/10/2026 12:05 pm", "DMY", (2026, 10, 3, 12, 5)),
        ("٠٣/١٠/٢٠٢٦ ٢:٠٥ م", "DMY", (2026, 10, 3, 14, 5)),
        ("03/10/2026 2:05 ص", "DMY", (2026, 10, 3, 2, 5)),
        ("29/02/2028", "DMY", (2028, 2, 29)),
    ],
)
def test_a_date_is_read_in_jordan_time(text: str, date_format: DateFormat, local: tuple[int, ...]) -> None:
    found = parse_date(text, date_format)
    assert found is not None
    year, month, day, *clock = local
    hour, minute, second = [*clock, 0, 0, 0][:3]
    assert found.astimezone(AMMAN) == datetime(year, month, day, hour, minute, second, tzinfo=AMMAN)
    assert found.tzinfo is UTC


@pytest.mark.parametrize(
    ("text", "date_format"),
    [
        *(("31/02/2026", "DMY"), ("29/02/2026", "DMY"), ("13/13/2026", "DMY"), ("10/13/2026", "DMY")),
        *(("26/10/03", "YMD"), ("03/10/2026", "YMD"), ("2026/10/03", "DMY"), ("3/10-2026", "DMY")),
        *(("03/10/1999", "DMY"), ("03/10/0026", "DMY"), ("03/10/226", "DMY"), ("00/10/2026", "DMY")),
        *(("03/10/2026 24:00", "DMY"), ("03/10/2026 13:00 PM", "DMY"), ("03/10/2026 0:30 AM", "DMY")),
        *(("03/10/2026 10:60", "DMY"), ("46298", "DMY"), ("", "DMY"), ("03/10/2026 x", "DMY")),
        *(("3 Oct 2026", "DMY"), ("03/10/2026 10:00 +03:00", "DMY"), ("1447/04/11", "YMD")),
    ],
)
def test_an_uncertain_date_is_refused(text: str, date_format: DateFormat) -> None:
    assert parse_date(text, date_format) is None


def test_midnight_belongs_to_the_new_day_in_jordan() -> None:
    assert parse_date("03/10/2026", "DMY") == datetime(2026, 10, 2, 21, tzinfo=UTC)
    assert parse_date("03/10/2026 00:00", "DMY") == parse_date("03/10/2026", "DMY")
    assert parse_date("02/10/2026 23:59", "DMY") == datetime(2026, 10, 2, 20, 59, tzinfo=UTC)


@given(st.dates(datetime(2000, 1, 1).date(), datetime(2099, 12, 31).date()))  # noqa: DTZ001
def test_a_day_stays_the_same_day_also_when_the_clocks_changed(day: object) -> None:
    found = parse_date(str(day), "YMD")
    assert found is not None
    assert found.astimezone(AMMAN).date() == day


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["01/02/2026", "03/04/2026"], None),
        (["01/02/2026", "13/02/2026"], "DMY"),
        (["01/02/2026", "02/13/2026"], "MDY"),
        (["13/02/2026", "02/13/2026"], None),
        (["2026-02-01"], "YMD"),
        (["2026-02-01", "13/02/2026"], None),
        (["26/03/01", "13/02/26"], None),
        (["٠١/٠٢/٢٠٢٦", "١٣/٠٢/٢٠٢٦"], "DMY"),
        (["Closing balance", "", "13/02/2026"], "DMY"),
        ([], None),
    ],
)
def test_the_date_format_is_detected_only_when_nothing_else_fits(
    values: list[str], expected: DateFormat | None
) -> None:
    assert detect_date_format(values) == expected
