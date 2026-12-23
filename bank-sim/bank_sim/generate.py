"""Builds the requests, the bank rows and the answer key from one seed.

The answer comes from how a row was made. This module must never import the matching engine: an answer key
calculated by the code it checks would prove nothing.
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from app.matching.reference import ALPHABET, check_character, is_valid

from bank_sim.names import bank_spelling, person

# Jordan has used UTC+3 all year since 2022.
AMMAN = timezone(timedelta(hours=3))
FIRST_DAY = date(2026, 10, 1)
DAYS = 60
CLOSED_AFTER = 20
FILS = Decimal("0.001")
SMALLEST_DUE = Decimal("0.010")
ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

PRICES = [
    Decimal(p) for p in ("5.000", "7.500", "12.500", "15.250", "20.000", "35.750", "120.000", "1250.000")
]
PRICE_WEIGHTS = (10, 14, 20, 14, 20, 12, 7, 3)
# The code is the only part of a note that matters, so it also appears without any text around it.
NOTES = (
    "{}",
    "{}",
    "Ref {}",
    "{} workshop fees",
    "رسوم الورشة {}",
    "{} شكرا",
    "دفعة الدورة {} مع الشكر",
    "CliQ transfer {}",
)
NOTES_WITHOUT_CODE = (
    "",
    "",
    "رسوم الورشة",
    "workshop fees",
    "دفعة الدورة",
    "CliQ transfer",
    "course payment",
)
LONG_NOTES = (
    "تحويل رسوم الاشتراك في الدورة ",
    "Payment of the workshop fees ref ",
    "دفعة كاملة عن الورشة رقم ",
)
UNRELATED_NOTES = (
    "راتب",
    "Salary",
    "حوالة عائلية",
    "Rent",
    "سداد دين",
    "INV-20931",
    "Order 7K3M9P",
    "TQ-2026",
    "",
)
OUTGOING_NOTES = ("Card purchase", "فاتورة كهرباء", "Cash withdrawal", "إيجار القاعة", "Bank fee")


class Label(StrEnum):
    CLEAN = "clean"
    CODE_TYPO = "code_typo"
    MISSING_CODE = "missing_code"
    WRONG_AMOUNT = "wrong_amount"
    SEVERAL_PEOPLE = "several_people"
    INSTALMENTS = "instalments"
    DUPLICATE = "duplicate"
    LATE = "late"
    UNRELATED = "unrelated"
    OUTGOING = "outgoing"
    REPEATED_NAME = "repeated_name"
    TRUNCATED_NOTE = "truncated_note"
    CANCELLED = "cancelled"
    SHARED_CODE = "shared_code"


@dataclass(frozen=True)
class Payer:
    """One line of the app's payers export."""

    name: str
    code: str
    amount: Decimal


@dataclass(frozen=True)
class Request:
    id: UUID
    reference: str
    payer_name: str
    amount_due: Decimal
    state: Literal["open", "cancelled", "closed", "paid"]
    opens_at: datetime
    closes_at: datetime

    @property
    def due(self) -> Decimal:
        """What is still owed before this statement."""
        return Decimal("0.000") if self.state == "paid" else self.amount_due


@dataclass(frozen=True)
class Transaction:
    id: UUID
    amount: Decimal
    direction: Literal["in", "out"]
    booked_at: datetime
    sender_name: str
    note: str
    bank_reference: str


@dataclass(frozen=True)
class Expected:
    request_id: UUID
    amount: Decimal


@dataclass(frozen=True)
class Answer:
    """`expected` says whose money it is. It is empty when the row has nothing to do with any request."""

    transaction_id: UUID
    scenario: Label
    expected: tuple[Expected, ...]
    auto_confirm_allowed: bool


@dataclass(frozen=True)
class Scenario:
    """`answers[i]` belongs to `transactions[i]`."""

    seed: int
    requests: tuple[Request, ...]
    transactions: tuple[Transaction, ...]
    answers: tuple[Answer, ...]


@dataclass(frozen=True)
class _Plan:
    weight: int
    rows: int = 1
    payers: int = 1
    # Needs a request state or a name that the simulator cannot choose for requests that come from the app.
    own_requests: bool = False


PLANS = {
    Label.CLEAN: _Plan(50),
    Label.CODE_TYPO: _Plan(8),
    Label.MISSING_CODE: _Plan(8),
    Label.WRONG_AMOUNT: _Plan(6),
    Label.SEVERAL_PEOPLE: _Plan(4, payers=2),
    Label.INSTALMENTS: _Plan(3, rows=2),
    Label.DUPLICATE: _Plan(3, rows=2),
    Label.LATE: _Plan(3, own_requests=True),
    Label.UNRELATED: _Plan(8, payers=0),
    Label.OUTGOING: _Plan(8, payers=0),
    Label.REPEATED_NAME: _Plan(3, rows=2, own_requests=True),
    Label.TRUNCATED_NOTE: _Plan(3),
    Label.CANCELLED: _Plan(2, own_requests=True),
    Label.SHARED_CODE: _Plan(2, rows=2, payers=2),
}


class _Builder:
    def __init__(self, seed: int, payers: Sequence[Payer], start: date) -> None:
        self.rng = random.Random(seed)  # noqa: S311 - repeatable data, not a secret
        self.midnight = datetime.combine(start, time(), AMMAN)
        self.codes = {payer.code for payer in payers}
        self.requests: list[Request] = []
        self.rows: list[tuple[Transaction, Answer]] = []
        self.from_app = bool(payers)
        for payer in payers:
            self.request(name=payer.name, due=payer.amount, code=payer.code)
        self.waiting = list(self.requests)
        self.rng.shuffle(self.waiting)

    def uuid(self) -> UUID:
        return UUID(int=self.rng.getrandbits(128), version=4)

    def code(self) -> str:
        while True:
            body = "".join(self.rng.choices(ALPHABET, k=5))
            code = f"TQ-{body}{check_character(body)}"
            if code not in self.codes:
                self.codes.add(code)
                return code

    def request(
        self,
        state: Literal["open", "cancelled", "closed", "paid"] = "open",
        *,
        name: str | None = None,
        due: Decimal | None = None,
        code: str | None = None,
    ) -> Request:
        days = CLOSED_AFTER if state == "closed" else DAYS
        request = Request(
            id=self.uuid(),
            reference=code or self.code(),
            payer_name=name or person(self.rng),
            amount_due=due or self.rng.choices(PRICES, PRICE_WEIGHTS)[0],
            state=state,
            opens_at=self.midnight.astimezone(UTC),
            closes_at=(self.midnight + timedelta(days=days)).astimezone(UTC),
        )
        self.requests.append(request)
        return request

    def open_request(self) -> Request:
        """A request that no other row uses, so the answer for each row stays certain."""
        return self.waiting.pop() if self.from_app else self.request()

    def part_of(self, amount: Decimal) -> Decimal:
        return (amount * self.rng.randint(20, 80) / 100).quantize(FILS)

    def spell(self, code: str) -> str:
        """The code as people type it. Every spelling reads back as the same code."""
        text = code
        if self.rng.random() < 0.15:
            text = text.replace("0", "O").replace("1", self.rng.choice("IL"))
        dashless = text.replace("-", "")
        text = self.rng.choice(
            (text, text, text, dashless, f"TQ {text[3:6]} {text[6:]}", f"TQ-{text[3:6]}-{text[6:]}")
        )
        if self.rng.random() < 0.25:
            text = text.lower()
        return text.translate(ARABIC_DIGITS) if self.rng.random() < 0.15 else text

    def note(self, code: str) -> str:
        return self.rng.choice(NOTES).format(code)

    def add(
        self,
        label: Label,
        amount: Decimal,
        *owners: Request,
        note: str,
        sender: str | None = None,
        direction: Literal["in", "out"] = "in",
        auto: bool = False,
        after_day: int = 0,
    ) -> None:
        if sender is None:
            sender = bank_spelling(self.rng, owners[0].payer_name if owners else person(self.rng))
        minutes = self.rng.randrange(after_day * 24 * 60, DAYS * 24 * 60)
        transaction = Transaction(
            id=self.uuid(),
            amount=amount,
            direction=direction,
            booked_at=(self.midnight + timedelta(minutes=minutes)).astimezone(UTC),
            sender_name=sender,
            note=note,
            bank_reference=f"FT{self.uuid().hex[:12].upper()}",
        )
        # One owner gets the whole transfer, also when it is too much. Several owners get what each one owes.
        shares = [amount] if len(owners) == 1 else [owner.amount_due for owner in owners]
        expected = tuple(Expected(owner.id, share) for owner, share in zip(owners, shares, strict=True))
        self.rows.append((transaction, Answer(transaction.id, label, expected, auto)))

    def group(self, label: Label) -> None:
        """Adds all rows of one situation."""
        rng = self.rng
        match label:
            case Label.CLEAN:
                payer = self.open_request()
                # A relative often pays. The code decides, not the name.
                sender = bank_spelling(rng, person(rng)) if rng.random() < 0.1 else None
                code = self.spell(payer.reference)
                self.add(label, payer.amount_due, payer, note=self.note(code), sender=sender, auto=True)
            case Label.CODE_TYPO:
                payer = self.open_request()
                place = rng.randrange(3, 9)
                right = payer.reference
                wrong = rng.choice(ALPHABET.replace(right[place], ""))
                typo = right[:place] + wrong + right[place + 1 :]
                self.add(label, payer.amount_due, payer, note=self.note(self.spell(typo)))
            case Label.MISSING_CODE:
                payer = self.open_request()
                self.add(label, payer.amount_due, payer, note=rng.choice(NOTES_WITHOUT_CODE))
            case Label.WRONG_AMOUNT:
                payer = self.open_request()
                change = self.part_of(payer.amount_due)
                amount = payer.amount_due + rng.choice((change, -change))
                self.add(label, amount, payer, note=self.note(self.spell(payer.reference)))
            case Label.SEVERAL_PEOPLE:
                size = rng.randint(2, 4)
                payers = [
                    self.open_request()
                    for _ in range(min(size, len(self.waiting)) if self.from_app else size)
                ]
                codes = rng.choice((" ", ", ", " / ", " و ")).join(self.spell(p.reference) for p in payers)
                total = sum((p.amount_due for p in payers), Decimal())
                self.add(label, total, *payers, note=self.note(codes))
            case Label.INSTALMENTS:
                payer = self.open_request()
                first = self.part_of(payer.amount_due)
                for amount in (first, payer.amount_due - first):
                    self.add(label, amount, payer, note=self.note(self.spell(payer.reference)))
            case Label.DUPLICATE:
                paid_before = not self.from_app and rng.random() < 0.5
                payer = self.request("paid") if paid_before else self.open_request()
                for _ in range(1 if paid_before else 2):
                    self.add(label, payer.amount_due, payer, note=self.note(self.spell(payer.reference)))
            case Label.LATE:
                payer = self.request("closed")
                note = self.note(self.spell(payer.reference))
                self.add(label, payer.amount_due, payer, note=note, after_day=CLOSED_AFTER)
            case Label.UNRELATED:
                note = rng.choice(UNRELATED_NOTES)
                if rng.random() < 0.3:
                    # Looks right, but belongs to nobody: half pass the check character, half do not.
                    note = self.code()
                    if rng.random() < 0.5:
                        note = note[:-1] + rng.choice(ALPHABET.replace(note[-1], ""))
                amount = rng.choice((*PRICES, Decimal(rng.randint(1_000, 900_000)) / 1000))
                self.add(label, amount.quantize(FILS), note=note)
            case Label.OUTGOING:
                note, amount = rng.choice(OUTGOING_NOTES), Decimal(rng.randint(500, 300_000)) / 1000
                if self.requests and rng.random() < 0.25:
                    # Money going out with a real code and the exact amount must still pay for nothing.
                    target = rng.choice(self.requests)
                    note, amount = f"Refund {target.reference}", target.amount_due
                self.add(label, amount.quantize(FILS), note=note, direction="out")
            case Label.REPEATED_NAME:
                first_payer = self.request()
                namesake = self.request(name=first_payer.payer_name, due=first_payer.amount_due)
                note = self.note(self.spell(first_payer.reference))
                self.add(label, first_payer.amount_due, first_payer, note=note, auto=True)
                self.add(label, namesake.amount_due, namesake, note=rng.choice(NOTES_WITHOUT_CODE))
            case Label.TRUNCATED_NOTE:
                payer = self.open_request()
                cut = payer.reference[: rng.randint(4, 8)]
                self.add(label, payer.amount_due, payer, note=rng.choice(LONG_NOTES) + cut)
            case Label.CANCELLED:
                payer = self.request("cancelled")
                self.add(label, payer.amount_due, payer, note=self.note(self.spell(payer.reference)))
            case Label.SHARED_CODE:
                # The second person copied the first person's code.
                owner, friend = self.open_request(), self.open_request()
                for payer in (owner, friend):
                    self.add(label, payer.amount_due, payer, note=self.note(self.spell(owner.reference)))

    def possible(self, rows_left: int) -> list[Label]:
        return [
            label
            for label, plan in PLANS.items()
            if plan.rows <= rows_left
            and not (self.from_app and (plan.own_requests or plan.payers > len(self.waiting)))
        ]


def generate(
    seed: int, transactions: int, *, payers: Sequence[Payer] = (), start: date = FIRST_DAY
) -> Scenario:
    """The same arguments always give the same scenario. `payers` are open requests that already exist in an app."""
    if transactions < 1:
        raise ValueError("transactions must be at least 1")
    if len({payer.code for payer in payers}) != len(payers):
        raise ValueError("two payers have the same code")
    for payer in payers:
        if not is_valid(payer.code) or payer.amount < SMALLEST_DUE:
            raise ValueError(f"{payer.code}: needs a valid code and an amount of at least {SMALLEST_DUE}")

    builder = _Builder(seed, payers, start)
    # Every situation once, then by weight, so that a small statement also shows all of them.
    for label in PLANS:
        if label in builder.possible(transactions - len(builder.rows)):
            builder.group(label)
    while left := transactions - len(builder.rows):
        labels = builder.possible(left)
        builder.group(builder.rng.choices(labels, [PLANS[label].weight for label in labels])[0])
    if not payers:
        for _ in range(transactions // 10 + 1):
            builder.request()  # someone who has not paid

    builder.rows.sort(key=lambda row: row[0].booked_at)
    return Scenario(
        seed=seed,
        requests=tuple(builder.requests),
        transactions=tuple(transaction for transaction, _ in builder.rows),
        answers=tuple(answer for _, answer in builder.rows),
    )
