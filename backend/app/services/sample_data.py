"""Fills an empty organisation with small, clearly synthetic data, through the same services people use.

The names are made up, the emails use the reserved domain example.com and there are no phone numbers. Nothing here
confirms a payment: the statement is imported and matched by the usual jobs.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.importing.values import AMMAN
from app.models import Collection, Transaction
from app.services import collections, imports, payment_requests
from app.services.collections import CollectionInput, PriceOptionInput
from app.services.organisations import lock_organisation

TITLE = "Sample workshop / ورشة تجريبية"
# Longer than a real alias and impossible to misread, in case someone tries to pay it.
ALIAS = "NOT-A-REAL-ALIAS"
STUDENT = "Student / طالب"
REGULAR = "Regular / عادي"

PAYERS = (
    ("Lina Testwell", STUDENT),
    ("سلمى تجريبي", STUDENT),
    ("Adam Sampleton", REGULAR),
    ("كريم نموذجي", REGULAR),
    ("Maya Placeholder", STUDENT),
    ("Rami Placeholder", STUDENT),
    ("Tala Mockford", REGULAR),
    ("Noor Fakeworth", STUDENT),
    ("Sami Exampleson", STUDENT),
    ("هالة افتراضي", STUDENT),
    ("يزن وهمي", REGULAR),
    ("رنا خيالي", REGULAR),
)


def create_sample_data(session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID) -> uuid.UUID:
    """Returns the new collection. All or nothing, and the caller commits."""
    # Until the caller commits, nobody else can add a collection or a transaction to this organisation.
    lock_organisation(session, organisation_id)
    if session.scalar(
        select(
            or_(
                exists().where(Collection.organisation_id == organisation_id),
                exists().where(Transaction.organisation_id == organisation_id),
            )
        )
    ):
        raise AppError(409, "organisation_not_empty", "Sample data is only for an empty organisation.")

    # The services commit. Here a commit only ends a savepoint of the caller's transaction.
    with Session(
        session.connection(), join_transaction_mode="create_savepoint", expire_on_commit=False
    ) as steps:
        now = datetime.now(UTC)
        collection = collections.create_collection(
            steps,
            organisation_id,
            actor_id,
            CollectionInput(
                title=TITLE,
                cliq_alias=ALIAS,
                opens_at=now - timedelta(days=10),
                closes_at=now + timedelta(days=20),
                price_options=[
                    PriceOptionInput(label=STUDENT, amount=Decimal("15.000")),
                    PriceOptionInput(label=REGULAR, amount=Decimal("25.000")),
                ],
            ),
        ).collection
        collections.open_collection(steps, organisation_id, actor_id, collection.id)
        payers = [
            f"{name},{option},payer{number}@example.com"
            for number, (name, option) in enumerate(PAYERS, start=1)
        ]
        created, _ = payment_requests.import_requests(
            steps,
            collection=collection,
            content="\n".join(["name,price option,email", *payers]).encode(),
            actor_id=actor_id,
        )
        codes = {row["payer_name"]: row["reference"] for row, _ in created}
        upload = imports.upload(
            steps, organisation_id, actor_id, _statement(codes, now.astimezone(AMMAN).date())
        )
        if upload.mapping is None:
            raise RuntimeError("the sample statement has no recognisable header")
        imports.start(steps, organisation_id, actor_id, upload.statement.id, upload.mapping, None)
    return collection.id


def day_before(today: date, days: int) -> str:
    return (today - timedelta(days=days)).isoformat()


def _statement(codes: dict[str, str], today: date) -> bytes:
    """What each row should show stands next to it. Only the matching job decides."""
    rows = [
        "Date,Description,Sender,Amount,Reference",
        # Exact code and amount, in English and in Arabic.
        first_transfer(codes, today),
        f"{day_before(today, 6)},رسوم الورشة {codes['سلمى تجريبي']},سلمى تجريبي,15.000,SAMPLE-1002",
        # No code, so only the name and the amount point to a payer.
        f"{day_before(today, 5)},Workshop fee,ADAM SAMPLETON,25.000,SAMPLE-1003",
        # The code is right and the amount is not.
        f"{day_before(today, 4)},رسوم الورشة {codes['كريم نموذجي']},كريم نموذجي,20.000,SAMPLE-1004",
        # One transfer for two payers.
        f"{day_before(today, 3)},{codes['Maya Placeholder']} {codes['Rami Placeholder']},"
        "MAYA PLACEHOLDER,30.000,SAMPLE-1005",
        # Nothing to do with the collection.
        f"{day_before(today, 2)},Second-hand textbook,Dana Imaginary,7.500,SAMPLE-1006",
        f"{day_before(today, 2)},Printing (sample),Sample Print Shop,-12.000,SAMPLE-1007",
    ]
    return "\n".join(rows).encode()


def first_transfer(codes: dict[str, str], today: date) -> str:
    """The demo's statements repeat this row, to show that a transfer is never imported twice."""
    return f"{day_before(today, 7)},Workshop {codes['Lina Testwell']},LINA TESTWELL,15.000,SAMPLE-1001"
