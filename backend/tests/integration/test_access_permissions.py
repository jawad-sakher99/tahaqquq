"""Who may do what: every tenant route against every kind of caller."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.core.config import get_settings
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, CSRF_HEADER, new_token
from app.main import app
from app.models import ApiKey, UserSession
from app.services import invitations
from tests.factories import Factory
from tests.integration.access_routes import (
    CANARY_EMAIL,
    CANARY_PHONE,
    PAYER,
    ROLES,
    TENANT_ROUTES,
    TenantRoute,
    World,
    snapshot,
)

# Routes outside an organisation's address. Each has its own tests.
SIGNED_OUT_CHANGES = {
    ("POST", "/api/auth/sign-up"),
    ("POST", "/api/auth/verify-email"),
    ("POST", "/api/auth/resend-verification"),
    ("POST", "/api/auth/forgot-password"),
    ("POST", "/api/auth/reset-password"),
    ("POST", "/api/auth/sign-in"),
    ("POST", "/api/auth/demo"),
}
# Read or delete the session cookies, so they need the CSRF header.
COOKIE_CHANGES = {
    ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/sign-out"),
    ("PATCH", "/api/auth/me"),
    ("POST", "/api/organisations"),
    ("POST", "/api/invitations/accept"),
}
OTHER_ROUTES = {
    ("GET", "/api/openapi.json"),
    ("GET", "/api/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/api/config"),
    ("GET", "/api/health/live"),
    ("GET", "/api/health/ready"),
    ("GET", "/api/auth/me"),
    ("GET", "/api/organisations"),
    ("GET", "/api/public/payments/{token}"),
    ("POST", "/api/public/payments/{token}/claim"),
    ("POST", "/api/v1/collections/{collection_id}/payment-requests"),
    ("GET", "/api/v1/payment-requests/{request_id}"),
}
WEBSOCKETS = {"/api/organisations/{organisation_id}/live"}

# Every place in a body or a query that takes a record's id.
IDS_IN_INPUT = {
    ("GET", "/audit-events", "actor"),
    ("GET", "/audit-events", "target"),
    ("GET", "/collections", "cursor"),
    ("POST", "/collections", "price_options.id"),
    ("PUT", "/collections/{collection_id}", "price_options.id"),
    ("GET", "/collections/{collection_id}/payment-requests", "cursor"),
    ("POST", "/collections/{collection_id}/payment-requests", "price_option_id"),
    ("GET", "/dashboard", "collection_id"),
    ("GET", "/imports", "cursor"),
    # A new id that the form makes. One that is taken, here or elsewhere, is refused: test_money_allocations.py.
    ("POST", "/payment-requests/{request_id}/refunds", "id"),
    ("POST", "/review/{transaction_id}/confirm", "allocations.request_id"),
    ("POST", "/review/{transaction_id}/reject", "request_ids"),
    ("GET", "/webhook-deliveries", "cursor"),
}

every_route = pytest.mark.parametrize("route", TENANT_ROUTES, ids=lambda route: route.id)
CHANGING = [route for route in TENANT_ROUTES if route.changes]


@pytest.fixture(autouse=True)
def _no_emails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(invitations, "send_email", lambda *_: None)


@pytest.fixture
def client(db: Session) -> TestClient:
    """Without the start-up code, which only live updates need and which takes a second to stop."""
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


@pytest.fixture
def world(client: TestClient, make: Factory) -> World:
    return World(client, make)


def _code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def test_every_route_of_the_app_is_known_here() -> None:
    routes, sockets = set(), set()
    for context in iter_route_contexts(app.routes):
        assert context.path is not None
        if context.methods is None:
            sockets.add(context.path)
        else:
            routes |= {(method, context.path) for method in context.methods if method != "HEAD"}
    tenant = {(route.method, route.template) for route in TENANT_ROUTES}
    assert len(tenant) == len(TENANT_ROUTES)
    assert routes == tenant | SIGNED_OUT_CHANGES | COOKIE_CHANGES | OTHER_ROUTES
    assert sockets == WEBSOCKETS


def _uuid_fields(schema: dict[str, Any], schemas: dict[str, Any], name: str = "") -> Iterator[str]:
    if "$ref" in schema:
        schema = schemas[schema["$ref"].rsplit("/", 1)[1]]
    if schema.get("format") == "uuid":
        yield name
    for key, value in schema.get("properties", {}).items():
        yield from _uuid_fields(value, schemas, f"{name}.{key}".strip("."))
    for part in [schema.get("items"), *schema.get("anyOf", []), *schema.get("allOf", [])]:
        if part:
            yield from _uuid_fields(part, schemas, name)


def test_every_id_in_a_body_or_a_query_is_known_here() -> None:
    document = app.openapi()
    schemas = document["components"]["schemas"]
    found = set()
    for route in TENANT_ROUTES:
        operation = document["paths"][route.template][route.method.lower()]
        for parameter in operation.get("parameters", []):
            if parameter["in"] == "query":
                fields = _uuid_fields(parameter["schema"], schemas, parameter["name"])
                found |= {(route.method, route.path, name) for name in fields}
        for content in operation.get("requestBody", {}).get("content", {}).values():
            found |= {(route.method, route.path, name) for name in _uuid_fields(content["schema"], schemas)}
    assert found == IDS_IN_INPUT


@pytest.mark.parametrize(
    ("route", "role"),
    [(route, role) for route in TENANT_ROUTES for role in ROLES if role in route.roles],
    ids=lambda value: value.id if isinstance(value, TenantRoute) else value,
)
def test_a_permitted_role_gets_through(
    route: TenantRoute, role: Any, client: TestClient, make: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "demo_mode", route.demo)
    world = World(client, make, empty=route.empty)
    response = route.call(world.callers[role], world)
    assert response.status_code == route.status, response.text


@every_route
def test_everyone_else_is_refused_and_changes_nothing(
    route: TenantRoute, world: World, client: TestClient, make: Factory, db: Session
) -> None:
    stranger = make.caller(client, make.user())
    neighbour = make.caller(client, make.member(make.organisation()))
    before = snapshot(db)

    for role in ROLES:
        if role not in route.roles:
            assert _code(route.call(world.callers[role], world)) == (403, "forbidden"), role
    assert _code(route.call(stranger, world)) == (404, "not_found")
    assert _code(route.call(neighbour, world)) == (404, "not_found")

    url, options = f"/api{route.url(world)}", route.options(world)
    client.cookies.clear()
    signed_out = client.request(route.method, url, **options)
    assert _code(signed_out) == (401, "unauthenticated")
    key = {"Authorization": f"Bearer {world.secret}"}
    assert _code(client.request(route.method, url, headers=key, **options)) == (401, "unauthenticated")
    assert snapshot(db) == before

    db.query(UserSession).filter_by(user_id=world.users["owner"].id).update({"revoked_at": datetime.now(UTC)})
    db.commit()
    before = snapshot(db)
    assert _code(route.call(world.callers["owner"], world)) == (401, "unauthenticated")
    assert snapshot(db) == before


@pytest.mark.parametrize("route", CHANGING, ids=lambda route: route.id)
def test_a_change_without_the_csrf_header_is_refused(route: TenantRoute, world: World, db: Session) -> None:
    before = snapshot(db)
    for header in ("", "another-value"):
        response = route.call(world.callers["owner"], world, headers={CSRF_HEADER: header})
        assert _code(response) == (403, "csrf_failed")
    assert snapshot(db) == before


@pytest.mark.parametrize(("method", "path"), sorted(COOKIE_CHANGES))
def test_a_change_outside_an_organisation_needs_the_csrf_header(
    method: str, path: str, client: TestClient, make: Factory, db: Session
) -> None:
    caller = make.caller(client, make.user())
    body = {"language": "ar", "name": "New club", "token": "x"}
    before = snapshot(db)
    for header in ("", "another-value"):
        response = caller.request(method, path.removeprefix("/api"), json=body, headers={CSRF_HEADER: header})
        assert _code(response) == (403, "csrf_failed")
    # Equal but empty values are not a match either.
    empty = {"cookie": _cookies(caller).replace(f"{CSRF_COOKIE}=csrf", f"{CSRF_COOKIE}=")}
    assert _code(client.request(method, path, json=body, headers={**empty, CSRF_HEADER: ""}))[0] == 403
    assert snapshot(db) == before


def _cookies(caller: Any) -> str:
    return "; ".join(f"{name}={value}" for name, value in caller._cookies.items())


@pytest.mark.parametrize(
    "route", [route for route in TENANT_ROUTES if route.placeholders], ids=lambda route: route.id
)
def test_another_organisations_record_in_the_own_address_is_404(
    route: TenantRoute, world: World, client: TestClient, make: Factory, db: Session
) -> None:
    other = World(client, make)
    before = snapshot(db)
    foreign = route.call(world.callers["owner"], world, records=other)
    assert _code(foreign) == (404, "not_found")
    assert snapshot(db) == before

    other.ids = {name: uuid.uuid4() for name in other.ids}
    unknown = route.call(world.callers["owner"], world, records=other)
    assert {**foreign.json()["error"], "request_id": ""} == {**unknown.json()["error"], "request_id": ""}


INPUT_CASES: list[tuple[str, str, str, str, Any]] = [
    ("POST", "/collections", "option_id", "json", lambda i: _collection(i)),
    ("PUT", "/collections/{collection_id}", "option_id", "json", lambda i: _collection(i)),
    (
        "POST",
        "/collections/{collection_id}/payment-requests",
        "option_id",
        "json",
        lambda i: {**PAYER, "price_option_id": i},
    ),
    (
        "POST",
        "/review/{transaction_id}/confirm",
        "request_id",
        "json",
        lambda i: {"allocations": [{"request_id": i, "amount": "1.000"}]},
    ),
    ("POST", "/review/{transaction_id}/reject", "request_id", "json", lambda i: {"request_ids": [i]}),
    ("GET", "/dashboard", "collection_id", "params", lambda i: {"collection_id": i}),
    ("GET", "/collections", "collection_id", "params", lambda i: {"cursor": i}),
    (
        "GET",
        "/collections/{collection_id}/payment-requests",
        "request_id",
        "params",
        lambda i: {"cursor": i},
    ),
    ("GET", "/imports", "import_id", "params", lambda i: {"cursor": i}),
    ("GET", "/webhook-deliveries", "delivery_id", "params", lambda i: {"cursor": i}),
]


def _collection(option_id: str) -> dict[str, Any]:
    option = {"id": option_id, "label": "Stolen", "amount": "1.000"}
    return {"title": "New", "cliq_alias": "EXAMPLE", "price_options": [option]}


@pytest.mark.parametrize(
    ("method", "path", "record", "where", "build"), INPUT_CASES, ids=[f"{c[0]} {c[1]}" for c in INPUT_CASES]
)
def test_another_organisations_record_in_a_body_or_query_is_404(
    method: str,
    path: str,
    record: str,
    where: str,
    build: Any,
    world: World,
    client: TestClient,
    make: Factory,
    db: Session,
) -> None:
    other = World(client, make)
    route = next(route for route in TENANT_ROUTES if (route.method, route.path) == (method, path))
    before = snapshot(db)
    response = world.callers["owner"].request(method, route.url(world), **{where: build(other.text(record))})
    assert response.status_code == 404, response.text
    assert snapshot(db) == before


def test_a_foreign_and_an_unknown_price_option_get_the_same_answer(
    world: World, client: TestClient, make: Factory
) -> None:
    other = World(client, make)
    url = f"/organisations/{world.organisation.id}/collections/{world.text('collection_id')}/payment-requests"
    for option_id in (other.text("option_id"), str(uuid.uuid4())):
        response = world.callers["owner"].post(url, json={**PAYER, "price_option_id": option_id})
        assert _code(response) == (404, "price_option_unknown")


def test_a_split_with_one_foreign_share_saves_no_share(
    world: World, client: TestClient, make: Factory, db: Session
) -> None:
    other = World(client, make)
    shares = [{"request_id": w.text("request_id"), "amount": "1.000"} for w in (world, other)]
    before = snapshot(db)
    url = f"/organisations/{world.organisation.id}/review/{world.text('transaction_id')}/confirm"
    assert _code(world.callers["owner"].post(url, json={"allocations": shares})) == (404, "not_found")
    assert snapshot(db) == before


def test_filters_with_another_organisations_ids_find_nothing(
    world: World, client: TestClient, make: Factory
) -> None:
    other = World(client, make)
    other_base = f"/organisations/{other.organisation.id}"
    renamed = other.callers["owner"].request("PATCH", other_base, json={"auto_confirm": False})
    assert renamed.status_code == 200
    url = f"/organisations/{world.organisation.id}/audit-events"
    for params in ({"actor": str(other.users["owner"].id)}, {"target": str(other.organisation.id)}):
        assert world.callers["owner"].get(url, params=params).json()["items"] == []


def test_lists_hold_only_the_own_organisations_records(
    world: World, client: TestClient, make: Factory
) -> None:
    other = World(client, make)
    foreign = {str(value) for value in (*other.ids.values(), other.organisation.id)}
    for route in TENANT_ROUTES:
        if route.method == "GET" and "export" not in route.path:
            answer = route.call(world.callers["owner"], world).text
            assert not [value for value in foreign if value in answer], route.id


# What a role sees


def test_a_viewer_sees_no_contact_details_anywhere(world: World) -> None:
    owner, viewer = world.callers["owner"], world.callers["viewer"]
    refund = next(route for route in TENANT_ROUTES if route.path.endswith("/refunds"))
    assert refund.call(owner, world).status_code == 201
    contacts = (CANARY_PHONE, "0791234567", "791234567", CANARY_EMAIL)
    for route in TENANT_ROUTES:
        if route.method == "GET" and "viewer" in route.roles:
            answer = route.call(viewer, world)
            assert not [value for value in contacts if value.encode() in answer.content], route.id
    history = f"/organisations/{world.organisation.id}/payment-requests/{world.text('paid_id')}/history"
    assert viewer.get(history).json()["refunds"][0]["note"] is None
    assert "0791234567" in owner.get(history).json()["refunds"][0]["note"]


@pytest.mark.parametrize("text", ["0791234567", "79123", CANARY_EMAIL, "canary.payer"])
def test_a_viewer_cannot_find_a_payer_by_a_masked_detail(world: World, text: str) -> None:
    url = f"/organisations/{world.organisation.id}/collections/{world.text('collection_id')}/payment-requests"
    assert len(world.callers["treasurer"].get(url, params={"q": text}).json()["items"]) == 2
    assert world.callers["viewer"].get(url, params={"q": text}).json()["items"] == []


def test_the_web_app_is_told_the_permissions_that_the_api_enforces(world: World) -> None:
    expected = {
        "viewer": {"view"},
        "treasurer": {
            "view",
            "view_contacts",
            "manage_collections",
            "import_statements",
            "review",
            "view_audit",
        },
        "owner": {
            "view",
            "view_contacts",
            "manage_collections",
            "import_statements",
            "review",
            "view_audit",
            "manage_members",
            "manage_integrations",
            "manage_organisation",
        },
    }
    for role, permissions in expected.items():
        answer = world.callers[role].get(f"/organisations/{world.organisation.id}").json()  # type: ignore[index]
        assert (answer["role"], set(answer["permissions"])) == (role, permissions)
        assert len(world.callers[role].get("/organisations").json()["items"]) == 1  # type: ignore[index]


# The public API


def _with_key(client: TestClient, secret: str, method: str, path: str, **options: Any) -> Response:
    headers = {"Authorization": f"Bearer {secret}", "Idempotency-Key": "one", **options.pop("headers", {})}
    response: Response = client.request(method, f"/api/v1{path}", headers=headers, **options)
    return response


def test_an_api_key_reaches_its_own_organisation_only(
    world: World, client: TestClient, make: Factory, db: Session
) -> None:
    other = World(client, make)
    db.query(ApiKey).update({"last_used_at": datetime.now(UTC)})
    db.commit()
    before = snapshot(db)
    create = f"/collections/{other.text('collection_id')}/payment-requests"
    assert _code(_with_key(client, world.secret, "POST", create, json=PAYER)) == (404, "not_found")
    read = f"/payment-requests/{other.text('request_id')}"
    assert _code(_with_key(client, world.secret, "GET", read)) == (404, "not_found")
    assert snapshot(db) == before

    own = f"/collections/{world.text('collection_id')}/payment-requests"
    assert _with_key(client, world.secret, "POST", own, json=PAYER).status_code == 201
    assert _with_key(client, world.secret, "GET", f"/payment-requests/{world.text('request_id')}").is_success


@pytest.mark.parametrize("scope", ["payment_requests:read", "payment_requests:write"])
def test_an_api_key_is_limited_to_its_scope(
    scope: str, world: World, client: TestClient, db: Session
) -> None:
    db.query(ApiKey).update({"scopes": [scope]})
    db.commit()
    create = f"/collections/{world.text('collection_id')}/payment-requests"
    write = _with_key(client, world.secret, "POST", create, json=PAYER)
    read = _with_key(client, world.secret, "GET", f"/payment-requests/{world.text('request_id')}")
    allowed, refused = (read, write) if scope.endswith("read") else (write, read)
    assert allowed.is_success
    assert _code(refused) == (403, "scope_missing")


def test_the_public_api_takes_no_session_no_wrong_and_no_revoked_key(
    world: World, client: TestClient, db: Session
) -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = [
        ("POST", f"/collections/{world.text('collection_id')}/payment-requests", {"json": PAYER}),
        ("GET", f"/payment-requests/{world.text('request_id')}", {}),
    ]
    prefix = world.secret.rsplit("_", 1)[0]
    session = {"cookie": _cookies(world.callers["owner"]), CSRF_HEADER: "csrf"}
    before = snapshot(db)
    for method, path, options in calls:
        signed_in = client.request(
            method, f"/api/v1{path}", headers={**session, "Idempotency-Key": "one"}, **options
        )
        assert _code(signed_in) == (401, "invalid_api_key")
        for wrong in ("", "tq_", f"{prefix}_{new_token()}", prefix, world.secret + "x", world.secret[3:]):
            assert _code(_with_key(client, wrong, method, path, **options)) == (401, "invalid_api_key")
    assert snapshot(db) == before
    revoke = f"/organisations/{world.organisation.id}/api-keys/{world.text('key_id')}/revoke"
    assert world.callers["owner"].post(revoke).status_code == 204
    for method, path, options in calls:
        assert _code(_with_key(client, world.secret, method, path, **options)) == (401, "invalid_api_key")


# Live updates


def _close_code(client: TestClient, organisation_id: uuid.UUID, headers: dict[str, str]) -> int:
    with (
        pytest.raises(WebSocketDisconnect) as closed,
        client.websocket_connect(f"/api/organisations/{organisation_id}/live", headers=headers) as socket,
    ):
        socket.receive_text()
    return closed.value.code


def test_live_updates_are_for_members_on_our_own_site_only(
    world: World, client: TestClient, make: Factory
) -> None:
    with client:
        _check_live(world, client, make)


def _check_live(world: World, client: TestClient, make: Factory) -> None:
    origin = {"origin": "http://localhost:25173"}
    viewer = {"cookie": _cookies(world.callers["viewer"])}
    neighbour = {"cookie": _cookies(make.caller(client, make.member(make.organisation())))}
    organisation_id = world.organisation.id
    assert ACCESS_COOKIE in viewer["cookie"]
    assert _close_code(client, organisation_id, origin) == 4401
    assert _close_code(client, organisation_id, {**origin, **neighbour}) == 4404
    for wrong in (
        {},
        {"origin": "https://attacker.example"},
        {"origin": "http://localhost:25173.evil.example"},
    ):
        assert _close_code(client, organisation_id, {**wrong, **viewer}) == 4403
    url = f"/api/organisations/{organisation_id}/live"
    with client.websocket_connect(url, headers={**origin, **viewer}) as socket:
        rename = world.callers["owner"].request(
            "PATCH", f"/organisations/{organisation_id}", json={"auto_confirm": False}
        )
        assert rename.status_code == 200
        assert socket.receive_text() == "changed"
