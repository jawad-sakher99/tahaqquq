"""Every tenant route, who may use it and what it writes to the audit log, written by hand from docs/PLAN.md.

The tests compare this table with the routes of the running app, so a new route fails until someone decides here who
may use it.
"""

import hashlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import hash_token
from app.models import (
    Allocation,
    ApiKey,
    Base,
    Invitation,
    MatchSuggestion,
    PriceOption,
    StatementImport,
    WebhookDelivery,
    WebhookEndpoint,
)
from app.models.accounts import Role
from tests.factories import Caller, Factory

ROLES: tuple[Role, ...] = ("owner", "treasurer", "viewer")
EVERYONE = frozenset(ROLES)
TREASURER = frozenset({"owner", "treasurer"})
OWNER = frozenset({"owner"})

# In every name, note and title below. Nothing that a person typed may reach the audit log or the application log.
CANARY = "CANARY"
CANARY_PHONE = "+962791234567"
CANARY_EMAIL = "canary.payer@example.com"
STATEMENT = (
    f"Date,Amount,Sender,Note\n01/06/2026,15.000,{CANARY} Sender,{CANARY} transfer 0791234567\n".encode()
)
MAPPING = {
    "header_row": 0,
    "date": 0,
    "date_format": "DMY",
    "amount_mode": "signed",
    "amount": 1,
    "sender": 2,
    "note": 3,
}


class World:
    """One organisation with a record of every kind, and a person in every role."""

    def __init__(self, client: TestClient, make: Factory, *, empty: bool = False) -> None:
        self.organisation = make.organisation()
        self.users = {role: make.member(self.organisation, role) for role in ROLES}
        self.second_owner = make.member(self.organisation, "owner")
        self.callers = {role: make.caller(client, user) for role, user in self.users.items()}
        self.ids: dict[str, uuid.UUID] = {"user_id": self.users["viewer"].id}
        if not empty:
            self._fill(make)

    def _fill(self, make: Factory) -> None:
        organisation, now = self.organisation, datetime.now(UTC)
        owner_id = self.users["owner"].id
        collection = make.collection(organisation, title=f"{CANARY} title", cliq_alias=f"{CANARY}ALIAS")
        draft = make.collection(organisation, title=f"{CANARY} draft", status="draft")
        closed = make.collection(organisation, title=f"{CANARY} closed", status="closed")
        contact = {"payer_name": f"{CANARY} Payer", "phone": CANARY_PHONE, "email": CANARY_EMAIL}
        self.page_token = f"{CANARY}-page-{uuid.uuid4()}"
        request = make.request(collection, **contact)
        request.page_token_hash = hash_token(self.page_token)
        paid = make.request(collection, **contact)
        statement = make.statement(organisation)
        texts = {"sender_name": f"{CANARY} Sender", "note": f"{CANARY} note"}
        transaction = make.transaction(statement, **texts)
        used = make.transaction(statement, **texts)
        dismissed = make.transaction(statement, dismissed_at=now, dismissed_by=owner_id, **texts)
        common: dict[str, Any] = {"organisation_id": organisation.id}
        option = PriceOption(
            id=uuid.uuid4(),
            collection_id=collection.id,
            label=f"{CANARY} price",
            amount=Decimal(15),
            **common,
        )
        allocation = Allocation(
            id=uuid.uuid4(),
            transaction_id=used.id,
            request_id=paid.id,
            amount=Decimal(15),
            source="manual",
            **common,
        )
        webhook = WebhookEndpoint(
            id=uuid.uuid4(),
            url=f"https://1.1.1.1/{CANARY}",
            secret_encrypted="x",
            events=["payment.updated"],
            **common,
        )
        self.secret = f"tq_{uuid.uuid4().hex[:12]}_{uuid.uuid4().hex}"
        key = ApiKey(
            id=uuid.uuid4(),
            name=f"{CANARY} key",
            prefix=self.secret.split("_")[1],
            key_hash=hash_token(self.secret),
            scopes=["payment_requests:read", "payment_requests:write"],
            **common,
        )
        invitation = Invitation(
            id=uuid.uuid4(),
            email=CANARY_EMAIL,
            role="viewer",
            token_hash=uuid.uuid4().hex,
            invited_by=owner_id,
            expires_at=now + timedelta(days=1),
            **common,
        )
        upload = StatementImport(
            id=uuid.uuid4(),
            file_sha256=hashlib.sha256(STATEMENT).hexdigest(),
            content=STATEMENT,
            status="uploaded",
            created_by=owner_id,
            **common,
        )
        suggestion = MatchSuggestion(
            transaction_id=transaction.id,
            request_id=request.id,
            rule="M5",
            amount=Decimal(15),
            score=50,
            reasons=[],
            engine_version="test",
            **common,
        )
        make.session.add_all(
            [
                option,
                PriceOption(collection_id=draft.id, label="Draft", amount=Decimal(15), **common),
                allocation,
                webhook,
                key,
                invitation,
                upload,
                suggestion,
            ]
        )
        make.session.commit()
        delivery = WebhookDelivery(
            id=uuid.uuid4(),
            endpoint_id=webhook.id,
            event="payment.updated",
            payload={"data": {}},
            status="delivered",
            created_at=now,
            **common,
        )
        make.session.add(delivery)
        make.session.commit()
        self.ids |= {
            "collection_id": collection.id,
            "draft_id": draft.id,
            "closed_id": closed.id,
            "option_id": option.id,
            "request_id": request.id,
            "paid_id": paid.id,
            "transaction_id": transaction.id,
            "dismissed_id": dismissed.id,
            "allocation_id": allocation.id,
            "webhook_id": webhook.id,
            "delivery_id": delivery.id,
            "key_id": key.id,
            "invitation_id": invitation.id,
            "import_id": upload.id,
        }

    def text(self, name: str) -> str:
        return str(self.ids[name])


Options = Callable[[World], dict[str, Any]]


def _nothing(_: World) -> dict[str, Any]:
    return {}


def _json(**body: Any) -> Options:
    return lambda _: {"json": body}


@dataclass(frozen=True)
class TenantRoute:
    method: str
    path: str  # below /api/organisations/{organisation_id}
    roles: frozenset[str]
    status: int = 200
    options: Options = _nothing
    # The audit event it writes, or why it writes none.
    event: str | None = None
    no_event: str | None = None
    # Placeholders filled with another record than the one of the same name.
    use: dict[str, str] = field(default_factory=dict)
    empty: bool = False  # needs an organisation without records
    demo: bool = False  # answers 404 outside the public demo

    @property
    def id(self) -> str:
        return f"{self.method} {self.path or '/'}"

    @property
    def template(self) -> str:
        return f"/api/organisations/{{organisation_id}}{self.path}"

    @property
    def changes(self) -> bool:
        return self.method != "GET"

    @property
    def placeholders(self) -> list[str]:
        return [part[1:-1] for part in self.path.split("/") if part.startswith("{")]

    def url(self, world: World, records: World | None = None) -> str:
        """`records` is where the ids below the organisation come from, if not from the same organisation."""
        path = self.path
        for name in self.placeholders:
            path = path.replace(f"{{{name}}}", (records or world).text(self.use.get(name, name)))
        return f"/organisations/{world.organisation.id}{path}"

    def call(self, caller: Caller, world: World, *, records: World | None = None, **options: Any) -> Response:
        return caller.request(self.method, self.url(world, records), **{**self.options(world), **options})


def _collection_body(world: World) -> dict[str, Any]:
    option = {"id": world.text("option_id"), "label": f"{CANARY} new label", "amount": "16.000"}
    return {"json": {"title": f"{CANARY} new title", "cliq_alias": f"{CANARY}NEW", "price_options": [option]}}


PAYER = {"payer_name": f"{CANARY} New", "phone": CANARY_PHONE, "email": CANARY_EMAIL, "amount_due": "15.000"}
PAYER_FILE = f"name,phone,email,amount\n{CANARY} Csv,0791234567,{CANARY_EMAIL},15.000\n".encode()

_COLLECTION = "/collections/{collection_id}"
_REQUEST = "/payment-requests/{request_id}"
_REVIEW = "/review/{transaction_id}"
_IMPORT = "/imports/{import_id}"
_WEBHOOK = "/webhooks/{webhook_id}"

R = TenantRoute
TENANT_ROUTES = [
    # The organisation and its members
    R("GET", "", EVERYONE),
    R(
        "PATCH",
        "",
        OWNER,
        options=_json(name=f"{CANARY} club", auto_confirm=False),
        event="organisation.updated",
    ),
    R("DELETE", "", OWNER, 204, _json(name="Example club"), event="organisation.deleted"),
    R("GET", "/members", EVERYONE),
    R("PATCH", "/members/{user_id}", OWNER, 204, _json(role="treasurer"), event="member.role_changed"),
    R("DELETE", "/members/{user_id}", OWNER, 204, event="member.removed"),
    R("POST", "/leave", EVERYONE, 204, event="member.left"),
    R("GET", "/invitations", OWNER),
    R(
        "POST",
        "/invitations",
        OWNER,
        201,
        _json(email="canary.guest@example.com", role="viewer"),
        event="invitation.created",
    ),
    R("DELETE", "/invitations/{invitation_id}", OWNER, 204, event="invitation.revoked"),
    R("POST", "/sample-data", OWNER, 201, event="collection.created", empty=True),
    # Collections and payers
    R("GET", "/collections", EVERYONE),
    R(
        "POST",
        "/collections",
        TREASURER,
        201,
        _json(title=f"{CANARY} title", cliq_alias=f"{CANARY}ALIAS"),
        event="collection.created",
    ),
    R("GET", _COLLECTION, EVERYONE),
    R("PUT", _COLLECTION, TREASURER, options=_collection_body, event="collection.updated"),
    R(
        "POST",
        f"{_COLLECTION}/open",
        TREASURER,
        event="collection.opened",
        use={"collection_id": "draft_id"},
    ),
    R("POST", f"{_COLLECTION}/close", TREASURER, event="collection.closed"),
    R("GET", f"{_COLLECTION}/personal-data", OWNER),
    R(
        "POST",
        f"{_COLLECTION}/delete-personal-data",
        OWNER,
        204,
        _json(title=f"{CANARY} closed"),
        event="collection.personal_data_deleted",
        use={"collection_id": "closed_id"},
    ),
    R("GET", f"{_COLLECTION}/payment-requests", EVERYONE),
    R(
        "POST",
        f"{_COLLECTION}/payment-requests",
        TREASURER,
        201,
        _json(**PAYER),
        event="payment_request.created",
    ),
    R(
        "POST",
        f"{_COLLECTION}/payment-requests/import",
        TREASURER,
        201,
        lambda _: {"files": {"file": ("payers.csv", PAYER_FILE)}},
        event="payment_request.imported",
    ),
    R(
        "PATCH",
        _REQUEST,
        TREASURER,
        options=_json(payer_name=f"{CANARY} Edited", phone="0797654321", amount_due="17.000"),
        event="payment_request.updated",
    ),
    R("POST", f"{_REQUEST}/cancel", TREASURER, event="payment_request.cancelled"),
    R("POST", f"{_REQUEST}/new-link", TREASURER, event="payment_request.link_replaced"),
    R("GET", f"{_REQUEST}/history", EVERYONE),
    # Statements
    R("GET", "/imports", EVERYONE),
    R(
        "POST",
        "/imports",
        TREASURER,
        201,
        lambda _: {"files": {"file": ("statement.csv", STATEMENT)}},
        no_event="nothing is imported yet; import.started follows",
    ),
    R("GET", _IMPORT, TREASURER),
    R("POST", f"{_IMPORT}/preview", TREASURER, options=_json(mapping=MAPPING), no_event="only reads"),
    R(
        "POST",
        f"{_IMPORT}/start",
        TREASURER,
        options=_json(mapping=MAPPING, save_layout_as=f"{CANARY} layout"),
        event="import.started",
    ),
    R("POST", f"{_IMPORT}/cancel", TREASURER, event="import.cancelled"),
    R("GET", "/demo-statements", TREASURER, demo=True),
    # Review
    R("GET", "/review", TREASURER),
    R("GET", "/review/counts", TREASURER),
    R("GET", "/review/search", TREASURER, options=lambda _: {"params": {"q": CANARY}}),
    R(
        "POST",
        f"{_REVIEW}/confirm",
        TREASURER,
        options=lambda w: {
            "json": {"allocations": [{"request_id": w.text("request_id"), "amount": "15.000"}]}
        },
        event="allocation.created",
    ),
    R(
        "POST",
        f"{_REVIEW}/reject",
        TREASURER,
        204,
        lambda w: {"json": {"request_ids": [w.text("request_id")]}},
        event="suggestion.rejected",
    ),
    R("POST", f"{_REVIEW}/dismiss", TREASURER, 204, event="transaction.dismissed"),
    R(
        "POST",
        f"{_REVIEW}/restore",
        TREASURER,
        204,
        event="transaction.restored",
        use={"transaction_id": "dismissed_id"},
    ),
    R("POST", "/allocations/{allocation_id}/reverse", TREASURER, 204, event="allocation.reversed"),
    R(
        "POST",
        f"{_REQUEST}/refunds",
        TREASURER,
        201,
        _json(id=str(uuid.uuid4()), amount="5.000", note=f"{CANARY} refund to 0791234567"),
        event="refund.recorded",
        use={"request_id": "paid_id"},
    ),
    # Reports and the audit log
    R("GET", "/dashboard", EVERYONE),
    R("GET", "/reports/collections/{collection_id}", EVERYONE),
    R("GET", "/reports/collections/{collection_id}/export", EVERYONE),
    R("GET", "/reports/reconciliation", EVERYONE),
    R("GET", "/reports/reconciliation/export", EVERYONE),
    R("GET", "/audit-events", TREASURER),
    R("GET", "/audit-events/verify", TREASURER),
    # Integrations
    R("GET", "/api-keys", OWNER),
    R(
        "POST",
        "/api-keys",
        OWNER,
        201,
        _json(name=f"{CANARY} key", scopes=["payment_requests:read"]),
        event="api_key.created",
    ),
    R("POST", "/api-keys/{key_id}/revoke", OWNER, 204, event="api_key.revoked"),
    R("GET", "/webhooks", OWNER),
    # An address literal, so no name is looked up. Nothing is sent, because no job runs.
    R("POST", "/webhooks", OWNER, 201, _json(url=f"https://1.1.1.1/new-{CANARY}"), event="webhook.created"),
    R("PATCH", _WEBHOOK, OWNER, options=_json(enabled=False), event="webhook.updated"),
    R("DELETE", _WEBHOOK, OWNER, 204, event="webhook.deleted"),
    R("POST", f"{_WEBHOOK}/test", OWNER, 202, no_event="changes no payment, member or setting"),
    R("GET", "/webhook-deliveries", OWNER),
    R(
        "POST",
        "/webhook-deliveries/{delivery_id}/resend",
        OWNER,
        202,
        no_event="changes no payment, member or setting",
    ),
]


def snapshot(session: Session) -> dict[str, str | None]:
    """A checksum of every table except the rate limit counters, which also count refused calls."""
    session.rollback()  # see what others committed
    result = {
        table.name: session.scalar(
            text(f'SELECT md5(string_agg(t::text, chr(10) ORDER BY t::text)) FROM "{table.name}" t')
        )
        for table in Base.metadata.sorted_tables
        if table.name != "rate_limits"
    }
    session.rollback()
    return result
