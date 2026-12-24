"""The organiser's list of payers, and the name a payer sees. No database."""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.api.payment_requests import mask_email, mask_phone
from app.core.errors import AppError
from app.models import PriceOption
from app.services.payer_csv import MAX_BYTES, MAX_ROWS, PayerRow, clean_name, normalise_phone, parse_payers
from app.services.public_payments import first_name

EARLY = PriceOption(id=uuid.uuid4(), label="Early bird", amount=Decimal("10.000"))
FULL = PriceOption(id=uuid.uuid4(), label="السعر الأساسي", amount=Decimal("15.000"))


def rows(text: str | bytes, options: tuple[PriceOption, ...] = (EARLY, FULL)) -> list[PayerRow]:
    return parse_payers(text.encode() if isinstance(text, str) else text, options).rows


def refusal(text: str | bytes, options: tuple[PriceOption, ...] = (EARLY, FULL)) -> tuple[str, Any]:
    with pytest.raises(AppError) as caught:
        rows(text, options)
    return caught.value.code, caught.value.details


def bad(text: str) -> list[tuple[int, list[str]]]:
    code, details = refusal(text)
    assert code == "payer_file_bad_lines"
    return [(line["line"], line["reasons"]) for line in details]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1256"])
@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_a_list_from_excel_is_read(encoding: str, delimiter: str) -> None:
    lines = [["الاسم", "رقم الهاتف", "المبلغ"], ["ليلى أحمد", "0791234567", "12.500"]]
    text = "\r\n".join(delimiter.join(line) for line in lines)
    assert rows(text.encode(encoding)) == [
        PayerRow("ليلى أحمد", "+962791234567", None, Decimal("12.500"), None)
    ]


@pytest.mark.parametrize(
    ("text", "amount"),
    [("15", "15"), ("0.001", "0.001"), ("١٢٫٥٠٠", "12.5"), ('"1,234.500"', "1234.5"), ("۱۵", "15")],
)
def test_an_amount_is_read_exactly(text: str, amount: str) -> None:
    assert rows(f"name,amount\nSami,{text}")[0].amount_due == Decimal(amount)


@pytest.mark.parametrize(
    "text",
    [
        *('"12,500"', '"0,500"', "0", "0.000", "-5", "5.0001", "1e3", "15 JOD", "NaN", "1000000000", "10²"),
        *("1 000", "٫", ".", "5.", "+5", "'5", "=5", "five", '"1.234,500"', '"12,50"'),
    ],
)
def test_a_doubtful_amount_is_refused(text: str) -> None:
    assert bad(f"name,amount\nSami,{text}") == [(2, ["amount_invalid"])]


@given(st.integers(1, 10**12 - 1), st.booleans(), st.booleans())
def test_an_amount_is_read_as_written_or_refused(fils: int, thousands: bool, decimal_comma: bool) -> None:
    amount = Decimal(fils).scaleb(-3)
    text = f"{amount:,.3f}" if thousands else f"{amount:.3f}"
    if decimal_comma:
        text = text.translate(str.maketrans(",.", ".,"))
    try:
        [row] = rows(f'name,amount\nSami,"{text}"')
    except AppError:
        assert decimal_comma
        return
    assert row.amount_due == amount


def test_every_bad_line_is_listed_with_every_reason_and_nothing_is_kept() -> None:
    text = (
        "name,phone,email,amount\n"
        "Sami,0791234567,sami@example.com,5\n"
        ",12,x,\n"
        '"Two\nlines",0791234567,,5\n'
        "\n"
        f"{'x' * 201},,,0\n"
        "Rami,,,1,234.500\n"
    )
    assert bad(text) == [
        (3, ["name_missing", "phone_invalid", "email_invalid", "amount_missing"]),
        (7, ["name_too_long", "amount_invalid"]),
        (8, ["too_many_values"]),
    ]


def test_price_options_give_the_amount_and_an_amount_wins() -> None:
    text = "name,option,amount\nA,EARLY  bird,\nB,السعر الاساسي,\nC,Early bird,7.5\n"
    assert [(row.amount_due, row.price_option_id) for row in rows(text)] == [
        (Decimal(10), EARLY.id),
        (Decimal(15), FULL.id),
        (Decimal("7.5"), EARLY.id),
    ]
    assert rows("name,amount\nA,Early bird")[0].price_option_id == EARLY.id
    assert bad("name,option\nA,Late") == [(2, ["price_option_unknown"])]
    assert bad("name,option,amount\nA,Late,5") == [(2, ["price_option_unknown"])]


def test_two_options_with_one_label_are_not_chosen_from() -> None:
    twin = PriceOption(id=uuid.uuid4(), label="early BIRD", amount=Decimal("99.000"))
    code, details = refusal("name,option\nA,Early bird", (EARLY, twin))
    assert (code, details[0]["reasons"]) == ("payer_file_bad_lines", ["price_option_unknown"])


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"", "payer_file_empty"),
        (b"\n\n", "payer_file_empty"),
        (b"name,amount\n", "payer_file_empty"),
        (b"Sami,5\n", "payer_file_header"),
        (b"name,phone\nSami,1\n", "payer_file_header"),
        (b"name,amount,price\nSami,5,6\n", "payer_file_repeated_column"),
        (b'name,amount\n"Sami,5\nRami,6\n', "payer_file_unreadable"),
        ("name,amount\nSami,5\n".encode("utf-16"), "payer_file_header"),
        (b"PK\x03\x04 not a csv file", "payer_file_header"),
        (b"x" * (MAX_BYTES + 1), "payer_file_too_large"),
        (b"name,amount\n" + b"A,5\n" * (MAX_ROWS + 1), "payer_file_too_many_rows"),
    ],
)
def test_a_file_that_is_no_list_is_refused_with_its_reason(content: bytes, code: str) -> None:
    assert refusal(content)[0] == code


def test_unknown_columns_are_named() -> None:
    assert parse_payers(b"name,Seat,amount,\nSami,4,5,\n", ()).ignored_columns == ["Seat"]


@given(st.binary(max_size=200))
def test_no_bytes_end_in_an_unexpected_error(content: bytes) -> None:
    for start in (b"", b"name,phone,email,amount\n"):
        try:
            parse_payers(start + content, (EARLY,))
        except AppError:
            continue


@pytest.mark.parametrize(
    ("text", "phone"),
    [
        *(("0791234567", "+962791234567"), ("791234567", "+962791234567"), ("962791234567", "+962791234567")),
        *(("00962 79 123 4567", "+962791234567"), ("+962 (0)79-123-4567", "+962791234567")),
        *(("٠٧٩١٢٣٤٥٦٧", "+962791234567"), ("\u202a079 123 4567\u202c", "+962791234567")),
        *(("06 461 2345", "+96264612345"), ("+44 20 7946 0958", "+442079460958")),
    ],
)
def test_one_phone_has_one_form(text: str, phone: str) -> None:
    assert normalise_phone(text) == phone


@pytest.mark.parametrize(
    "text",
    ["", "079123456", "07912345678", "0191234567", "+9621234567", "abc", "+1", "2079460958000", "079123456x"],
)
def test_a_phone_that_cannot_be_called_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        normalise_phone(text)


@pytest.mark.parametrize("name", ["", "  ", "a\x00b", "a\x7fb", "a\ud800", "x" * 201])
def test_a_name_that_cannot_be_shown_is_refused(name: str) -> None:
    with pytest.raises(ValueError):
        clean_name(name)


@pytest.mark.parametrize("name", ["\u200b", "\u200f\u200e", "\u2060 \u200d"])
def test_a_name_of_invisible_characters_is_no_name(name: str) -> None:
    with pytest.raises(ValueError):
        clean_name(name)


@pytest.mark.parametrize(
    ("full", "shown"),
    [
        ("Sami Ali", "Sami"),
        ("Sami", "Sami"),
        ("  ليلى   أحمد ", "ليلى"),
        ("عبد الله أحمد", "عبد الله"),
        ("عبدالله أحمد", "عبدالله"),
        ("أبو بكر سالم", "أبو بكر"),
        ("ام كلثوم سالم", "ام كلثوم"),
        ("ABU Bakr Salem", "ABU Bakr"),
        ("Abdel Rahman Saleh", "Abdel Rahman"),
        ("Abd El Rahman Saleh", "Abd El Rahman"),
        ("Abd Al Rahman Saleh", "Abd Al Rahman"),
        ("Abdul-Rahman Saleh", "Abdul-Rahman"),
        ("عبد", "عبد"),
        ("", ""),
    ],
)
def test_the_payer_page_shows_a_whole_first_name_only(full: str, shown: str) -> None:
    assert first_name(full) == shown


@pytest.mark.parametrize("phone", ["+962791234567", "+96264612345", "+442079460958", "+12345678"])
def test_a_masked_phone_shows_four_digits_at_most(phone: str) -> None:
    masked = mask_phone(phone)
    assert sum(character.isdigit() for character in masked) <= 4
    assert phone.removeprefix("+962") not in masked


def test_a_masked_email_shows_one_letter() -> None:
    assert mask_email("sami.ali@example.com") == "s•••@•••"
