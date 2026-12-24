from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from app.core.money import MAX_AMOUNT, Money, PositiveMoney, format_money
from app.services.status import PaymentStatus, payment_status

money = st.decimals(min_value=0, max_value=MAX_AMOUNT, places=3)
MONEY: TypeAdapter[Decimal] = TypeAdapter(Money)
POSITIVE: TypeAdapter[Decimal] = TypeAdapter(PositiveMoney)


@given(money)
def test_money_survives_a_round_trip_through_json(amount: Decimal) -> None:
    text = MONEY.dump_json(amount)
    assert text == f'"{format_money(amount)}"'.encode()
    assert MONEY.validate_json(text) == amount


@pytest.mark.parametrize("amount", ["0.0001", "1.2345", "1000000000", "NaN", "-Infinity", "", "12,5", None])
def test_money_refuses_what_the_database_cannot_hold(amount: object) -> None:
    with pytest.raises(ValidationError):
        MONEY.validate_python(amount)


@pytest.mark.parametrize("amount", [0.1, 1.0, True, False])
def test_money_refuses_floats_and_booleans(amount: object) -> None:
    with pytest.raises(ValidationError):
        MONEY.validate_python(amount)


def test_the_limits_of_money_are_accepted() -> None:
    assert MONEY.validate_python("999999999.999") == MAX_AMOUNT
    assert POSITIVE.validate_python("0.001") == Decimal("0.001")
    for amount in ("0", "0.000", "-0.001"):
        with pytest.raises(ValidationError):
            POSITIVE.validate_python(amount)


@pytest.mark.parametrize(
    ("allocated", "refunded", "expected"),
    [
        ("0", "0", "unpaid"),
        ("0.001", "0", "partial"),
        ("19.999", "0", "partial"),
        ("20.000", "0", "paid"),
        ("20.001", "0", "overpaid"),
        ("40.000", "20.000", "paid"),
        ("40.000", "19.999", "overpaid"),
        ("20.000", "0.001", "partial"),
        ("20.000", "20.000", "refunded"),
        ("0", "20.000", "refunded"),
    ],
)
def test_status_follows_the_table_of_the_plan(allocated: str, refunded: str, expected: str) -> None:
    numbers = {"due": Decimal(20), "allocated": Decimal(allocated), "refunded": Decimal(refunded)}
    assert payment_status(**numbers, cancelled=False) == expected
    assert payment_status(**numbers, cancelled=True) == "cancelled"


@given(money.filter(bool), money, money)
def test_paid_means_exactly_the_amount_due(due: Decimal, allocated: Decimal, refunded: Decimal) -> None:
    status: PaymentStatus = payment_status(due=due, allocated=allocated, refunded=refunded, cancelled=False)
    assert (status == "paid") == (allocated - refunded == due)
    assert (status == "overpaid") == (allocated - refunded > due)
