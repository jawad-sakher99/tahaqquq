"""Builds synthetic data straight in the database. Tests that check a route or a service use the real one instead."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from app.core.security import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    CSRF_HEADER,
    create_access_token,
    hash_token,
    new_token,
)
from app.matching.reference import new_code
from app.models import (
    Collection,
    Membership,
    Organisation,
    PaymentRequest,
    StatementImport,
    Transaction,
    User,
    UserSession,
)
from app.models.accounts import Role


class Caller:
    """A signed-in browser: sends the session cookies and the CSRF header. `path` starts after /api."""

    def __init__(self, client: TestClient, user_id: uuid.UUID, family_id: uuid.UUID) -> None:
        self._client = client
        self.user_id = user_id
        self._cookies = {ACCESS_COOKIE: create_access_token(user_id, family_id), CSRF_COOKIE: "csrf"}

    def request(self, method: str, path: str, **options: Any) -> Response:
        cookies = "; ".join(f"{name}={value}" for name, value in self._cookies.items())
        headers = {"cookie": cookies, CSRF_HEADER: "csrf", **options.pop("headers", {})}
        response: Response = self._client.request(method, f"/api{path}", headers=headers, **options)
        return response

    def get(self, path: str, **options: Any) -> Response:
        return self.request("GET", path, **options)

    def post(self, path: str, **options: Any) -> Response:
        return self.request("POST", path, **options)


class Factory:
    """Every method commits, so other sessions and threads see the rows."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _save[Row](self, row: Row) -> Row:
        self.session.add(row)
        self.session.commit()
        return row

    def user(self, email: str | None = None) -> User:
        """Has no usable password. Use the sign-up route to test passwords."""
        return self._save(
            User(
                id=uuid.uuid4(),
                email=email or f"{uuid.uuid4().hex[:10]}@example.com",
                password_hash="none",
                email_verified_at=datetime.now(UTC),
            )
        )

    def organisation(self, *, auto_confirm: bool = True) -> Organisation:
        return self._save(Organisation(id=uuid.uuid4(), name="Example club", auto_confirm=auto_confirm))

    def member(self, organisation: Organisation, role: Role = "owner") -> User:
        user = self.user()
        self._save(Membership(organisation_id=organisation.id, user_id=user.id, role=role))
        return user

    def caller(self, client: TestClient, user: User) -> Caller:
        family_id = uuid.uuid4()
        self._save(
            UserSession(
                user_id=user.id,
                family_id=family_id,
                token_hash=hash_token(new_token()),
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        return Caller(client, user.id, family_id)

    def collection(self, organisation: Organisation, **values: Any) -> Collection:
        """Open, and its dates include every transaction made by `transaction`."""
        now = datetime.now(UTC)
        defaults = {
            "title": "Workshop",
            "cliq_alias": "EXAMPLE",
            "status": "open",
            "opens_at": now - timedelta(days=30),
            "closes_at": now + timedelta(days=30),
        }
        return self._save(
            Collection(id=uuid.uuid4(), organisation_id=organisation.id, **{**defaults, **values})
        )

    def request(self, collection: Collection, amount: str = "15.000", **values: Any) -> PaymentRequest:
        defaults = {"payer_name": "Example Payer", "reference": new_code()}
        return self._save(
            PaymentRequest(
                id=uuid.uuid4(),
                organisation_id=collection.organisation_id,
                collection_id=collection.id,
                amount_due=Decimal(amount),
                page_token_hash=hash_token(new_token()),
                **{**defaults, **values},
            )
        )

    def statement(self, organisation: Organisation) -> StatementImport:
        return self._save(
            StatementImport(
                id=uuid.uuid4(), organisation_id=organisation.id, file_sha256=uuid.uuid4().hex, status="done"
            )
        )

    def transaction(self, statement: StatementImport, amount: str = "15.000", **values: Any) -> Transaction:
        defaults = {"direction": "in", "booked_at": datetime.now(UTC) - timedelta(days=1)}
        return self._save(
            Transaction(
                id=uuid.uuid4(),
                organisation_id=statement.organisation_id,
                import_id=statement.id,
                amount=Decimal(amount),
                fingerprint=uuid.uuid4().hex,
                **{**defaults, **values},
            )
        )
