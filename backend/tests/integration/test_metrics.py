"""Metrics: labels are few and never private, and the queue numbers come from the database."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY, generate_latest
from sqlalchemy import NullPool, create_engine
from sqlalchemy.orm import Session

from app.api import demo as demo_routes
from app.core import metrics
from app.models import Job
from tests.factories import Factory


def requests_counted(method: str, route: str, status: str) -> float:
    labels = {"method": method, "route": route, "status": status}
    return REGISTRY.get_sample_value("tahaqquq_http_requests_total", labels) or 0


def grows_by_one(call: Callable[[], object], method: str, route: str, status: str) -> None:
    before = requests_counted(method, route, status)
    call()
    assert requests_counted(method, route, status) == before + 1


def test_routes_are_counted_by_their_template(client: TestClient, make: Factory) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    collection = make.collection(organisation)
    base = "/api/organisations/{organisation_id}"
    path = f"/organisations/{organisation.id}/collections"
    grows_by_one(lambda: owner.get(path), "GET", f"{base}/collections", "2xx")
    one = f"{base}/collections/{{collection_id}}"
    grows_by_one(lambda: owner.get(f"{path}/{collection.id}"), "GET", one, "2xx")
    grows_by_one(lambda: owner.get(f"{path}/{uuid.uuid4()}"), "GET", one, "4xx")
    grows_by_one(lambda: owner.get(f"{path}/not-an-id"), "GET", one, "4xx")
    grows_by_one(
        lambda: client.get(f"/api/v1/payment-requests/{uuid.uuid4()}"),
        "GET",
        "/api/v1/payment-requests/{request_id}",
        "4xx",
    )


def test_unknown_routes_and_invented_methods_make_no_new_series(client: TestClient) -> None:
    grows_by_one(lambda: client.get("/api/private-1/x"), "GET", "unmatched", "4xx")
    grows_by_one(lambda: client.get("/private-2"), "GET", "unmatched", "4xx")
    grows_by_one(lambda: client.request("PRIVATE-3", "/private-4"), "other", "unmatched", "4xx")


def test_a_crash_is_counted_as_a_server_error(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def crash(**_: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(demo_routes, "ConfigOut", crash)
    grows_by_one(lambda: client.get("/api/config"), "GET", "/api/config", "5xx")


def test_no_label_holds_an_id_a_name_or_a_token(
    client: TestClient, make: Factory, run_jobs: Callable[[], int]
) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    base = f"/organisations/{organisation.id}"
    owner.post(f"{base}/sample-data")
    run_jobs()
    owner.get(f"{base}/review/search?q=private-5")
    owner.get(f"{base}/collections?cursor=private-6")
    client.get("/api/public/payments/private-7")
    client.request("DELETE", "/api/public/payments/private-8/claim")
    client.get("/api/auth/me/private-9")
    exported = generate_latest().decode()
    assert "tahaqquq_matches_total{" in exported
    for private in ("private", "PRIVATE", str(organisation.id), str(owner.user_id), "Lina", "TQ-"):
        assert private not in exported


def test_metrics_are_not_part_of_the_public_api(client: TestClient) -> None:
    for path in ("/metrics", "/api/metrics"):
        assert client.get(path).status_code == 404


def collect() -> dict[str, float]:
    return {
        ":".join([sample.name, *sample.labels.values()]): sample.value
        for metric in metrics.QueueCollector().collect()
        for sample in metric.samples
    }


def test_the_queue_numbers_show_waiting_dead_and_abandoned_jobs(db: Session) -> None:
    empty = collect()
    assert empty["tahaqquq_database_up"] == 1
    assert empty["tahaqquq_queue_oldest_due_seconds"] == 0
    assert empty["tahaqquq_queue_jobs:dead"] == 0

    now = datetime.now(UTC)
    db.add(Job(type="later", payload={}, run_after=now + timedelta(hours=1)))
    db.add(Job(type="done", payload={}, status="done", run_after=now - timedelta(days=1)))
    db.add(Job(type="dead", payload={}, status="dead", run_after=now - timedelta(days=1)))
    db.add(Job(type="busy", payload={}, status="running", leased_until=now + timedelta(minutes=1)))
    db.commit()
    calm = collect()
    assert calm["tahaqquq_queue_oldest_due_seconds"] == 0
    counts = [calm[f"tahaqquq_queue_jobs:{status}"] for status in ("queued", "running", "dead")]
    assert counts == [1, 1, 1]

    db.add(Job(type="due", payload={}, run_after=now - timedelta(minutes=2)))
    db.commit()
    assert 119 <= collect()["tahaqquq_queue_oldest_due_seconds"] <= 180
    lost = now - timedelta(minutes=10)
    db.add(Job(type="lost", payload={}, status="running", run_after=now, leased_until=lost))
    db.commit()
    assert 599 <= collect()["tahaqquq_queue_oldest_due_seconds"] <= 660


def test_a_database_outage_is_a_number_and_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    nowhere = create_engine(
        "postgresql+psycopg://x:x@127.0.0.1:1/x", poolclass=NullPool, connect_args={"connect_timeout": 2}
    )
    monkeypatch.setattr(metrics, "_scrape_engine", lambda: nowhere)
    assert collect() == {"tahaqquq_database_up": 0}
