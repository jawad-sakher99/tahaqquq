"""JOD has three decimals. Money is Decimal in Python, NUMERIC(12,3) in PostgreSQL and a string in JSON."""

from decimal import Decimal
from typing import Annotated

from pydantic import BeforeValidator, Field, PlainSerializer, WithJsonSchema

MAX_AMOUNT = Decimal("999999999.999")


def format_money(value: Decimal) -> str:
    return f"{value:.3f}"


def _reject_numbers(value: object) -> object:
    if isinstance(value, int | float):  # a bool is an int
        raise ValueError("send the amount as a string")
    return value


Money = Annotated[
    Decimal,
    BeforeValidator(_reject_numbers),
    Field(max_digits=12, decimal_places=3, allow_inf_nan=False),
    PlainSerializer(format_money, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "examples": ["12.500"]}),
]
PositiveMoney = Annotated[Money, Field(gt=0)]
