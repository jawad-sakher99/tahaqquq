"""Fills an empty local database for the k6 scripts and writes load/data.json with links and one session.

Run it from backend/ with DATABASE_URL and SECRET_KEY of the API under test:
    .venv/Scripts/python ../load/prepare.py
Local use only: data.json holds a working session.
"""

import csv
import io
import json
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.security import create_access_token, hash_token, new_token
from app.models import Membership, Organisation, User, UserSession
from app.services import collections, payment_requests
from app.services.collections import CollectionInput, PriceOptionInput

PAYERS = 1_000
STATEMENT_ROWS = 10_000


def main() -> None:
    if get_settings().environment == "production":
        raise SystemExit("Not on a production database.")
    now = datetime.now(UTC)
    with get_sessionmaker()() as session:
        user = User(
            id=uuid.uuid4(),
            email=f"load-{uuid.uuid4().hex[:8]}@example.com",
            password_hash="none",  # noqa: S106
            email_verified_at=now,
        )
        organisation = Organisation(id=uuid.uuid4(), name="Load test")
        session.add_all([user, organisation])
        session.flush()
        family = uuid.uuid4()
        session.add_all(
            [
                Membership(organisation_id=organisation.id, user_id=user.id, role="owner"),
                UserSession(
                    user_id=user.id,
                    family_id=family,
                    token_hash=hash_token(new_token()),
                    expires_at=now + timedelta(days=1),
                ),
            ]
        )
        session.commit()
        view = collections.create_collection(
            session,
            organisation.id,
            user.id,
            CollectionInput(
                title="Load test",
                cliq_alias="NOT-A-REAL-ALIAS",
                opens_at=now - timedelta(days=30),
                closes_at=now + timedelta(days=30),
                price_options=[PriceOptionInput(label="All", amount=Decimal("15.000"))],
            ),
        )
        collections.open_collection(session, organisation.id, user.id, view.collection.id)
        rows = "\n".join(["name,amount", *(f"Example Payer {n},15.000" for n in range(PAYERS))])
        created, _ = payment_requests.import_requests(
            session, collection=view.collection, content=rows.encode(), actor_id=user.id
        )
        session.commit()

    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(["Date", "Description", "Sender", "Amount", "Reference"])
    day = (now - timedelta(days=1)).date()
    for number in range(STATEMENT_ROWS):
        # One payment for every payer, then money that has nothing to do with them.
        paid = number < PAYERS
        note = created[number][0]["reference"] if paid else f"Unrelated {number}"
        writer.writerow([day, note, f"Example {number}", "15.000" if paid else "3.250", f"LOAD-{number}"])

    data = {
        "organisation": str(organisation.id),
        "access": create_access_token(user.id, family),
        "tokens": [token for _, token in created],
        "statement": text.getvalue(),
    }
    target = Path(__file__).parent / "data.json"
    target.write_text(json.dumps(data), "utf-8")
    sys.stdout.write(f"{target}: {PAYERS} payers, {STATEMENT_ROWS} statement rows\n")


if __name__ == "__main__":
    main()
