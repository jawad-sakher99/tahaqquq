"""Webhooks from the change of a payment to the receiver's answer."""

import json
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from http.server import HTTPServer
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker
from app.core.errors import AppError
from app.jobs.worker import run_next_job
from app.models import (
    Job,
    Organisation,
    PaymentRequest,
    Transaction,
    WebhookDelivery,
    WebhookEndpoint,
)
from app.services import rate_limit, safe_http, webhooks
from app.services.allocations import request_matching
from tests.factories import Caller, Factory
from tests.unit.test_webhooks_signature import load_receiver

# Addresses instead of names, so that nothing asks a name server. The calls themselves are replaced.
URL = "https://93.184.216.34/hook"
OTHER_URL = "https://93.184.216.35/hook"

RunJobs = Callable[[], int]


class Killed(BaseException):
    """Stands for a worker process that disappears."""


class Outbox:
    """Takes the place of the network."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, bytes, dict[str, str]]] = []
        self.answer: Callable[[str], int] = lambda _: 204

    def post(self, url: str, body: bytes, headers: dict[str, str]) -> int:
        self.sent.append((url, body, headers))
        return self.answer(url)

    @property
    def events(self) -> list[dict[str, Any]]:
        return [json.loads(body) for _, body, _ in self.sent]


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> Outbox:
    box = Outbox()
    monkeypatch.setattr(safe_http, "post", box.post)
    return box


class Shop:
    """An organisation with an owner, one collection and one webhook."""

    def __init__(self, make: Factory, client: TestClient) -> None:
        self.make = make
        self.organisation: Organisation = make.organisation()
        self.base = f"/organisations/{self.organisation.id}"
        self.owner: Caller = make.caller(client, make.member(self.organisation))
        self.collection = make.collection(self.organisation)
        self.statement = make.statement(self.organisation)

    def webhook(self, url: str = URL) -> dict[str, Any]:
        answer = self.owner.post(f"{self.base}/webhooks", json={"url": url})
        assert answer.status_code == 201, answer.text
        created: dict[str, Any] = answer.json()
        return created

    def confirm(self, transaction: Transaction, *requests: PaymentRequest) -> list[str]:
        answer = self.owner.post(
            f"{self.base}/review/{transaction.id}/confirm",
            json={"allocations": [{"request_id": str(r.id), "amount": str(r.amount_due)} for r in requests]},
        )
        assert answer.status_code == 200, answer.text
        ids: list[str] = answer.json()["allocation_ids"]
        return ids

    def paid(self) -> PaymentRequest:
        """One payment that was just confirmed, so one event is waiting."""
        request = self.make.request(self.collection)
        self.confirm(self.make.transaction(self.statement), request)
        return request

    def deliveries(self) -> list[dict[str, Any]]:
        answer = self.owner.get(f"{self.base}/webhook-deliveries")
        assert answer.status_code == 200, answer.text
        items: list[dict[str, Any]] = answer.json()["items"]
        return items

    def delivery(self) -> dict[str, Any]:
        [only] = self.deliveries()
        return only

    def resend(self) -> int:
        return self.owner.post(f"{self.base}/webhook-deliveries/{self.delivery()['id']}/resend").status_code


@pytest.fixture
def shop(make: Factory, client: TestClient) -> Shop:
    return Shop(make, client)


def make_due() -> None:
    """Moves everything that waits for its next attempt into the past."""
    past = datetime.now(UTC) - timedelta(seconds=1)
    with get_sessionmaker().begin() as session:
        session.execute(update(Job).where(Job.status == "queued").values(run_after=past))
        session.execute(
            update(WebhookDelivery)
            .where(WebhookDelivery.next_attempt_at.is_not(None))
            .values(next_attempt_at=past)
        )


def waiting_jobs(db: Session) -> int:
    db.rollback()
    return db.scalar(select(func.count()).select_from(Job).where(Job.status != "done")) or 0


# What is sent


def test_the_example_receiver_understands_a_real_delivery(
    shop: Shop, run_jobs: RunJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    receiver = load_receiver()
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(receiver.Receiver, "handle_event", lambda _, event: events.append(event))
    monkeypatch.setattr(receiver.Receiver, "log_message", lambda *_: None)
    monkeypatch.setattr(get_settings(), "webhook_allow_private", True)
    server = HTTPServer(("127.0.0.1", 0), receiver.Receiver)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        receiver.SECRET = shop.webhook(f"http://127.0.0.1:{server.server_port}/")["secret"]
        request = shop.paid()
        run_jobs()
        first = shop.delivery()
        assert (first["status"], first["response_code"], first["attempts"]) == ("delivered", 204, 1)
        assert shop.resend() == 202
        run_jobs()
        assert shop.delivery()["status"] == "delivered"
        assert len(events) == 1, "the receiver knows the repeated id"

        receiver.SECRET = "whsec_wrong"
        shop.paid()
        run_jobs()
        assert shop.deliveries()[0]["response_code"] == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
    [event] = events
    assert event["type"] == "payment.updated"
    assert event["id"] == first["id"]
    assert event["data"] == {
        "payment_request_id": str(request.id),
        "collection_id": str(shop.collection.id),
        "reference": request.reference,
        "amount_due": "15.000",
        "paid": "15.000",
        "remaining": "0.000",
        "status": "paid",
    }


def test_every_attempt_is_signed_with_the_time_it_is_sent(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    receiver = load_receiver()
    secret = shop.webhook()["secret"]
    outbox.answer = lambda _: 500
    shop.paid()
    start = 1_800_000_000
    for sent_at in (start, start + 3600):
        clock = SimpleNamespace(time=lambda now=sent_at: now + 0.7)
        monkeypatch.setattr("app.services.webhooks.time", clock)
        run_jobs()
        make_due()
    assert len(outbox.sent) == 2
    for (_, body, headers), sent_at in zip(outbox.sent, (start, start + 3600), strict=True):
        assert headers["Tahaqquq-Timestamp"] == str(sent_at)
        assert receiver.is_genuine(
            secret, headers["Tahaqquq-Timestamp"], headers["Tahaqquq-Signature"], body, sent_at
        )
        assert headers["Tahaqquq-Event-Id"] == json.loads(body)["id"]
    assert outbox.sent[0][1] == outbox.sent[1][1]


def test_each_change_of_a_payment_is_one_event_in_order(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    request = shop.make.request(shop.collection)
    path = f"{shop.base}/payment-requests/{request.id}"
    [allocation] = shop.confirm(shop.make.transaction(shop.statement), request)
    assert shop.owner.post(f"{shop.base}/allocations/{allocation}/reverse").status_code == 204
    assert shop.owner.request("PATCH", path, json={"amount_due": "20.000"}).status_code == 200
    shop.confirm(shop.make.transaction(shop.statement), request)
    refund = {"id": str(uuid.uuid4()), "amount": "5.000", "note": "x"}
    assert shop.owner.post(f"{path}/refunds", json=refund).status_code == 201
    assert shop.owner.post(f"{path}/cancel").status_code == 200
    run_jobs()

    events = sorted(outbox.events, key=lambda event: event["created_at"])
    assert [(e["data"]["status"], e["data"]["paid"], e["data"]["remaining"]) for e in events] == [
        ("paid", "15.000", "0.000"),
        ("unpaid", "0.000", "15.000"),
        ("unpaid", "0.000", "20.000"),
        ("partial", "15.000", "5.000"),
        ("partial", "10.000", "10.000"),
        ("cancelled", "10.000", "0.000"),
    ]
    assert len({event["id"] for event in events}) == 6
    assert len({event["created_at"] for event in events}) == 6


def test_nothing_is_sent_when_no_amount_or_state_changed(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    request = shop.make.request(shop.collection)
    path = f"{shop.base}/payment-requests/{request.id}"
    assert shop.owner.request("PATCH", path, json={"payer_name": "Other Payer"}).status_code == 200
    assert shop.owner.request("PATCH", path, json={"amount_due": "15.000"}).status_code == 200
    assert shop.owner.post(f"{path}/new-link").status_code == 200
    transaction = shop.make.transaction(shop.statement, "10.000")
    refused = shop.owner.post(
        f"{shop.base}/review/{transaction.id}/confirm",
        json={"allocations": [{"request_id": str(request.id), "amount": "15.000"}]},
    )
    assert refused.status_code >= 400
    run_jobs()
    assert shop.deliveries() == []
    assert outbox.sent == []


def test_an_automatic_confirmation_sends_one_event_and_a_second_run_none(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    request = shop.make.request(shop.collection)
    shop.make.transaction(shop.statement, note=request.reference)
    for _ in range(2):
        request_matching(db, shop.organisation.id)
        db.commit()
        run_jobs()
    [event] = outbox.events
    assert (event["data"]["payment_request_id"], event["data"]["status"]) == (str(request.id), "paid")


def test_a_split_transfer_sends_one_event_per_payment_to_every_address(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook(URL)
    shop.webhook(OTHER_URL)
    requests = [shop.make.request(shop.collection) for _ in range(2)]
    shop.confirm(shop.make.transaction(shop.statement, "30.000"), *requests)
    run_jobs()
    sent = sorted((url, json.loads(body)["data"]["payment_request_id"]) for url, body, _ in outbox.sent)
    assert sent == sorted((url, str(request.id)) for url in (URL, OTHER_URL) for request in requests)


def test_a_delivery_holds_no_personal_data(shop: Shop, outbox: Outbox, run_jobs: RunJobs) -> None:
    shop.webhook()
    request = shop.make.request(
        shop.collection, payer_name="Lina Testwell", phone="+962790000000", email="lina@example.com"
    )
    shop.confirm(
        shop.make.transaction(shop.statement, sender_name="LINA TESTWELL", note="from Lina"), request
    )
    run_jobs()
    [(_, body, headers)] = outbox.sent
    everything = (body.decode() + str(headers)).lower()
    for private in ("lina", "testwell", "790000000"):
        assert private not in everything


def test_only_the_own_organisation_hears_about_a_payment(
    shop: Shop, make: Factory, client: TestClient, outbox: Outbox, run_jobs: RunJobs
) -> None:
    other = Shop(make, client)
    other.webhook(OTHER_URL)
    shop.webhook(URL)
    shop.paid()
    run_jobs()
    assert [url for url, _, _ in outbox.sent] == [URL]
    assert other.deliveries() == []


# Retries


def test_a_failing_address_is_tried_again_for_about_a_day_and_then_given_up(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    outbox.answer = lambda _: 500
    shop.paid()
    pauses = [timedelta(minutes=m) for m in (1, 5, 30, 120, 360, 960)]
    assert timedelta(hours=24) < sum(pauses, timedelta()) < timedelta(hours=26)
    for number, pause in enumerate(pauses, start=1):
        before = datetime.now(UTC)
        run_jobs()
        assert run_jobs() == 0
        row = shop.delivery()
        assert (row["status"], row["attempts"], row["last_error"]) == ("pending", number, "bad_status")
        planned = datetime.fromisoformat(row["next_attempt_at"])
        assert before + pause <= planned <= datetime.now(UTC) + pause
        db.rollback()
        assert db.scalar(select(Job.run_after).where(Job.status == "queued")) == planned
        make_due()
    run_jobs()
    row = shop.delivery()
    assert (row["status"], row["attempts"], row["next_attempt_at"]) == ("failed", 7, None)
    assert (row["response_code"], row["delivered_at"]) == (500, None)
    assert waiting_jobs(db) == 0
    assert len(outbox.sent) == 7
    assert len({event["id"] for event in outbox.events}) == 1


@pytest.mark.parametrize(
    ("status", "delivered"),
    [(200, True), (299, True), (300, False), (307, False), (404, False), (199, False)],
)
def test_only_a_2xx_answer_counts_as_delivered(
    status: int, delivered: bool, shop: Shop, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    outbox.answer = lambda _: status
    shop.paid()
    run_jobs()
    row = shop.delivery()
    assert (row["status"], row["response_code"]) == ("delivered" if delivered else "pending", status)


def test_a_later_attempt_delivers_and_ends_the_retries(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    outbox.answer = lambda _: 503
    shop.paid()
    run_jobs()
    outbox.answer = lambda _: 200
    make_due()
    run_jobs()
    row = shop.delivery()
    assert (row["status"], row["attempts"], row["last_error"]) == ("delivered", 2, None)
    assert waiting_jobs(db) == 0


def _time_out(_: str) -> int:
    raise safe_http.DeliveryError("timeout")


def test_a_dead_address_is_called_once_and_holds_back_only_its_own_updates(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook(URL)
    shop.webhook(OTHER_URL)
    outbox.answer = lambda url: _time_out(url) if url == URL else 204
    for _ in range(4):
        shop.paid()
    run_jobs()
    called = [url for url, _, _ in outbox.sent]
    assert (called.count(URL), called.count(OTHER_URL)) == (1, 4)
    held = [row for row in shop.deliveries() if row["last_error"] == "held_back"]
    assert len(held) == 3
    assert all(row["status"] == "pending" and row["next_attempt_at"] for row in held)

    outbox.answer = lambda _: 204
    make_due()
    run_jobs()
    assert {row["status"] for row in shop.deliveries()} == {"delivered"}


def test_an_address_that_became_internal_is_refused_when_it_is_called(
    shop: Shop, db: Session, run_jobs: RunJobs
) -> None:
    shop.webhook()
    db.execute(update(WebhookEndpoint).values(url="https://10.0.0.1/hook"))
    db.commit()
    shop.paid()
    run_jobs()
    row = shop.delivery()
    assert (row["status"], row["last_error"]) == ("pending", "address_refused")


def test_a_worker_killed_after_sending_repeats_the_same_event(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.webhook()
    shop.paid()

    def killed(*_: Any) -> None:
        raise Killed

    with monkeypatch.context() as patch:
        patch.setattr(webhooks, "_record_attempt", killed)
        with pytest.raises(Killed):
            while run_next_job():
                pass
    assert shop.delivery()["status"] == "pending"
    db.execute(
        update(Job).where(Job.status == "running").values(leased_until=func.now() - timedelta(seconds=1))
    )
    db.commit()
    run_jobs()
    assert len(outbox.sent) == 2
    assert outbox.events[0] == outbox.events[1]
    row = shop.delivery()
    assert (row["status"], row["attempts"]) == ("delivered", 1)


def test_no_database_transaction_is_open_during_the_call(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    shop.paid()
    db.rollback()
    in_transaction: list[int] = []

    def look(_: str) -> int:
        with get_engine().connect() as connection:
            count = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                    " AND state LIKE 'idle in transaction%'"
                )
            )
        in_transaction.append(count or 0)
        return 204

    outbox.answer = look
    run_jobs()
    assert in_transaction == [0]


# Sending again


def test_a_resend_while_a_retry_waits_replaces_that_retry(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    outbox.answer = lambda _: 500
    shop.paid()
    run_jobs()
    assert shop.resend() == 202
    outbox.answer = lambda _: 204
    run_jobs()
    assert shop.delivery()["status"] == "delivered"
    assert len(outbox.sent) == 2
    make_due()
    run_jobs()
    assert len(outbox.sent) == 2, "the retry that was waiting must find nothing to do"


def test_a_resend_that_fails_keeps_one_chain_of_retries(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    outbox.answer = lambda _: 500
    shop.paid()
    run_jobs()
    shop.resend()
    run_jobs()
    assert shop.delivery()["attempts"] == 2
    for _ in range(10):
        make_due()
        run_jobs()
    assert len(outbox.sent) == 7
    assert shop.delivery()["status"] == "failed"


def test_a_given_up_or_delivered_event_can_be_sent_again_with_its_id(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs
) -> None:
    shop.webhook()
    shop.paid()
    run_jobs()
    assert shop.resend() == 202
    waiting = shop.delivery()
    assert (waiting["status"], waiting["attempts"], waiting["delivered_at"]) == ("pending", 0, None)
    run_jobs()
    db.execute(update(WebhookDelivery).values(status="failed", attempts=7, last_error="bad_status"))
    db.commit()
    assert shop.resend() == 202
    run_jobs()
    assert shop.delivery()["status"] == "delivered"
    assert len(outbox.sent) == 3
    assert len({event["id"] for event in outbox.events}) == 1


def test_a_person_can_send_to_an_address_that_holds_back_its_updates(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs
) -> None:
    webhook = shop.webhook()["webhook"]
    outbox.answer = _time_out
    shop.paid()
    run_jobs()
    outbox.answer = lambda _: 204
    assert shop.owner.post(f"{shop.base}/webhooks/{webhook['id']}/test").status_code == 202
    run_jobs()
    assert outbox.events[-1]["type"] == "test"
    assert shop.deliveries()[0]["status"] == "delivered"


def test_sending_by_hand_is_limited_for_each_organisation(
    shop: Shop, make: Factory, client: TestClient, outbox: Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Clock":
            return cls.fromtimestamp(now.timestamp(), tz)

    monkeypatch.setattr(rate_limit, "datetime", Clock)
    test = f"{shop.base}/webhooks/{shop.webhook()['webhook']['id']}/test"
    assert [shop.owner.post(test).status_code for _ in range(21)] == [202] * 20 + [429]
    other = Shop(make, client)
    test = f"{other.base}/webhooks/{other.webhook()['webhook']['id']}/test"
    assert other.owner.post(test).status_code == 202


# The endpoint changes while something waits


def test_an_event_that_waits_for_a_disabled_webhook_is_not_sent(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs
) -> None:
    path = f"{shop.base}/webhooks/{shop.webhook()['webhook']['id']}"
    outbox.answer = lambda _: 500
    shop.paid()
    run_jobs()
    assert shop.owner.request("PATCH", path, json={"enabled": False}).json()["enabled"] is False
    make_due()
    run_jobs()
    row = shop.delivery()
    assert (row["status"], row["last_error"]) == ("failed", "webhook_disabled")
    assert len(outbox.sent) == 1
    assert waiting_jobs(db) == 0
    assert shop.resend() == 409
    assert shop.owner.post(f"{path}/test").json()["error"]["code"] == "webhook_disabled"

    shop.paid()
    run_jobs()
    assert len(shop.deliveries()) == 1, "a disabled webhook collects nothing"
    outbox.answer = lambda _: 204
    assert shop.owner.request("PATCH", path, json={"enabled": True}).status_code == 200
    assert shop.resend() == 202
    run_jobs()
    assert shop.delivery()["status"] == "delivered"


def test_an_event_that_waits_for_a_deleted_webhook_is_not_sent(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs
) -> None:
    path = f"{shop.base}/webhooks/{shop.webhook()['webhook']['id']}"
    shop.paid()
    assert shop.owner.request("DELETE", path).status_code == 204
    run_jobs()
    assert outbox.sent == []
    assert shop.deliveries() == []
    assert waiting_jobs(db) == 0


def test_a_webhook_deleted_during_the_call_ends_quietly(
    shop: Shop, db: Session, outbox: Outbox, run_jobs: RunJobs
) -> None:
    path = f"{shop.base}/webhooks/{shop.webhook()['webhook']['id']}"
    shop.paid()

    def delete_it(_: str) -> int:
        assert shop.owner.request("DELETE", path).status_code == 204
        return 500

    outbox.answer = delete_it
    run_jobs()
    assert shop.deliveries() == []
    assert waiting_jobs(db) == 0


def test_a_changed_address_gets_the_waiting_events(shop: Shop, outbox: Outbox, run_jobs: RunJobs) -> None:
    path = f"{shop.base}/webhooks/{shop.webhook()['webhook']['id']}"
    shop.paid()
    assert shop.owner.request("PATCH", path, json={"url": OTHER_URL}).status_code == 200
    run_jobs()
    assert [url for url, _, _ in outbox.sent] == [OTHER_URL]


# Managing webhooks


def test_the_secret_is_shown_once_and_stored_encrypted(shop: Shop, db: Session, outbox: Outbox) -> None:
    created = shop.webhook()
    secret = created["secret"]
    assert secret.startswith("whsec_") and len(secret) > 40
    path = f"{shop.base}/webhooks"
    shop.paid()
    later = [
        shop.owner.get(path).text,
        shop.owner.request("PATCH", f"{path}/{created['webhook']['id']}", json={"enabled": False}).text,
        shop.owner.get(f"{shop.base}/webhook-deliveries").text,
        shop.owner.get(f"{shop.base}/audit-events").text,
    ]
    assert not any(secret.removeprefix("whsec_") in answer for answer in later)
    stored = db.execute(text("SELECT row_to_json(w)::text FROM webhook_endpoints w")).scalar_one()
    assert secret.removeprefix("whsec_") not in stored
    log = " ".join(db.scalars(text("SELECT row_to_json(a)::text FROM audit_events a")))
    assert "webhook.created" in log
    assert "93.184.216.34" not in log, "the address can hold a token of the other system"


def test_a_secret_from_another_key_ends_the_delivery(
    shop: Shop, outbox: Outbox, run_jobs: RunJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.webhook()
    shop.paid()
    with monkeypatch.context() as patch:
        patch.setattr(get_settings(), "secret_key", SecretStr("another-secret-key-that-is-long-enough"))
        run_jobs()
    row = shop.delivery()
    assert (row["status"], row["last_error"]) == ("failed", "secret_unreadable")
    assert outbox.sent == []


def test_simultaneous_requests_cannot_pass_the_limit_of_five(shop: Shop, db: Session) -> None:
    barrier = threading.Barrier(12)
    results: list[str] = []

    def create(number: int) -> None:
        with get_sessionmaker()() as session:
            barrier.wait(10)
            try:
                webhooks.create_endpoint(
                    session,
                    organisation_id=shop.organisation.id,
                    actor_id=shop.owner.user_id,
                    url=f"{URL}/{number}",
                )
                results.append("created")
            except AppError as error:
                results.append(error.code)

    threads = [threading.Thread(target=create, args=(number,), daemon=True) for number in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert sorted(results) == ["created"] * 5 + ["webhook_limit"] * 7
    assert db.scalar(select(func.count()).select_from(WebhookEndpoint)) == 5


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("https://127.0.0.1/", "webhook_address_refused"),
        ("https://169.254.169.254/latest/meta-data/", "webhook_address_refused"),
        ("https://[::ffff:10.0.0.1]/", "webhook_address_refused"),
        ("http://93.184.216.34/", "webhook_url_invalid"),
        ("https://93.184.216.34:5432/", "webhook_url_invalid"),
        ("https://user:pw@93.184.216.34/", "webhook_url_invalid"),
    ],
)
def test_a_bad_address_is_refused_when_it_is_added_or_changed(url: str, code: str, shop: Shop) -> None:
    path = f"{shop.base}/webhooks"
    good = shop.webhook()["webhook"]
    for answer in (
        shop.owner.post(path, json={"url": url}),
        shop.owner.request("PATCH", f"{path}/{good['id']}", json={"url": url}),
    ):
        assert (answer.status_code, answer.json()["error"]["code"]) == (422, code)
    assert [item["url"] for item in shop.owner.get(path).json()["items"]] == [URL]


@pytest.fixture
def strangers(shop: Shop, make: Factory, client: TestClient) -> Iterator[list[tuple[Caller, int]]]:
    yield [
        (make.caller(client, make.member(make.organisation())), 404),
        (make.caller(client, make.member(shop.organisation, "treasurer")), 403),
        (make.caller(client, make.member(shop.organisation, "viewer")), 403),
    ]


def test_only_owners_of_the_organisation_manage_webhooks(
    shop: Shop, db: Session, outbox: Outbox, strangers: list[tuple[Caller, int]]
) -> None:
    webhook = shop.webhook()["webhook"]["id"]
    shop.paid()
    delivery = shop.delivery()["id"]
    before = waiting_jobs(db)
    for caller, status in strangers:
        for method, path, body in (
            ("GET", "/webhooks", None),
            ("POST", "/webhooks", {"url": URL}),
            ("PATCH", f"/webhooks/{webhook}", {"enabled": False}),
            ("DELETE", f"/webhooks/{webhook}", None),
            ("POST", f"/webhooks/{webhook}/test", None),
            ("GET", "/webhook-deliveries", None),
            ("POST", f"/webhook-deliveries/{delivery}/resend", None),
        ):
            answer = caller.request(method, shop.base + path, json=body)
            assert answer.status_code == status, (method, path)
    assert waiting_jobs(db) == before


def test_an_id_of_another_organisation_does_not_exist(
    shop: Shop, db: Session, make: Factory, client: TestClient
) -> None:
    webhook = shop.webhook()["webhook"]["id"]
    shop.paid()
    delivery = shop.delivery()["id"]
    before = waiting_jobs(db)
    other = Shop(make, client)
    for method, path, body in (
        ("PATCH", f"/webhooks/{webhook}", {"enabled": False}),
        ("DELETE", f"/webhooks/{webhook}", None),
        ("POST", f"/webhooks/{webhook}/test", None),
        ("GET", f"/webhook-deliveries?cursor={delivery}", None),
        ("POST", f"/webhook-deliveries/{delivery}/resend", None),
        ("POST", f"/webhook-deliveries/{uuid.uuid4()}/resend", None),
    ):
        assert other.owner.request(method, other.base + path, json=body).status_code == 404, path
    assert shop.delivery()["status"] == "pending"
    assert waiting_jobs(db) == before


def test_the_delivery_log_pages_without_gaps_or_repeats(shop: Shop, db: Session) -> None:
    endpoint = uuid.UUID(shop.webhook()["webhook"]["id"])
    same_moment = datetime.now(UTC)
    ids = [uuid.uuid4() for _ in range(webhooks.PAGE_SIZE * 2 + 1)]
    db.add_all(
        WebhookDelivery(
            id=id_,
            organisation_id=shop.organisation.id,
            endpoint_id=endpoint,
            event="test",
            payload={"data": {}},
            created_at=same_moment,
        )
        for id_ in ids
    )
    db.commit()
    seen: list[str] = []
    cursor = ""
    for _ in range(3):
        page = shop.owner.get(f"{shop.base}/webhook-deliveries{cursor}").json()
        seen += [item["id"] for item in page["items"]]
        cursor = f"?cursor={page['next_cursor']}"
    assert page["next_cursor"] is None
    assert sorted(seen) == sorted(map(str, ids))
