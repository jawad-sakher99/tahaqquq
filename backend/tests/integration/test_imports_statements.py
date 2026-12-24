"""Statements from upload to transactions, through the real routes and the real worker."""

import importlib
import json
import sys
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.importing.files import MAX_FILE_BYTES, MAX_ROWS
from app.importing.values import AMMAN
from app.jobs.worker import run_next_job
from app.models import Allocation, AuditEvent, Job, LayoutProfile, Organisation, StatementImport, Transaction
from app.services import imports as service
from app.services.rate_limit import hit
from tests.factories import Caller, Factory

sys.path.insert(0, str(Path(__file__).parents[3] / "bank-sim"))
simulator: Any = importlib.import_module("bank_sim.generate")
layouts: Any = importlib.import_module("bank_sim.layouts")
answer_files: Any = importlib.import_module("bank_sim.files")

HEADER = "Date,Amount,Sender,Note,Reference"
MAPPING: dict[str, Any] = {
    **{"header_row": 0, "date": 0, "date_format": "DMY", "amount_mode": "signed", "amount": 1},
    **{"credit": None, "debit": None, "sender": 2, "note": 3, "reference": 4},
}


def csv(*lines: str, header: str = HEADER) -> bytes:
    return "\n".join([header, *lines, ""]).encode()


class Statements:
    """One member's imports."""

    def __init__(self, caller: Caller, organisation: Organisation, run_jobs: Callable[[], int]) -> None:
        self.caller = caller
        self.organisation = organisation
        self.base = f"/organisations/{organisation.id}/imports"
        self.run_jobs = run_jobs

    def upload(self, content: bytes, name: str = "statement.csv") -> Response:
        return self.caller.post(self.base, files={"file": (name, content)})

    def new(self, content: bytes) -> str:
        response = self.upload(content)
        assert response.status_code == 201, response.text
        return str(response.json()["import"]["id"])

    def preview(self, import_id: str, mapping: dict[str, Any] = MAPPING) -> Response:
        return self.caller.post(f"{self.base}/{import_id}/preview", json={"mapping": mapping})

    def start(self, import_id: str, mapping: dict[str, Any] = MAPPING, name: str | None = None) -> Response:
        body = {"mapping": mapping, "save_layout_as": name}
        return self.caller.post(f"{self.base}/{import_id}/start", json=body)

    def cancel(self, import_id: str) -> Response:
        return self.caller.post(f"{self.base}/{import_id}/cancel")

    def get(self, import_id: str) -> dict[str, Any]:
        response = self.caller.get(f"{self.base}/{import_id}")
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()
        return found

    def load(self, content: bytes, mapping: dict[str, Any] = MAPPING) -> dict[str, Any]:
        """The whole way, and the finished import."""
        import_id = self.new(content)
        started = self.start(import_id, mapping)
        assert started.status_code == 200, started.text
        assert started.json()["status"] == "queued"
        self.run_jobs()
        return self.get(import_id)


@pytest.fixture
def statements(client: TestClient, make: Factory, run_jobs: Callable[[], int]) -> Statements:
    organisation = make.organisation()
    return Statements(make.caller(client, make.member(organisation, "treasurer")), organisation, run_jobs)


def code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def counts(statement: dict[str, Any]) -> tuple[str, int, int, int, int]:
    return (
        statement["status"],
        *(statement[key] for key in ("total_rows", "imported_rows", "duplicate_rows", "bad_rows")),
    )


def stored(db: Session) -> list[Transaction]:
    db.rollback()
    return list(db.scalars(select(Transaction).order_by(Transaction.booked_at, Transaction.id)))


def content_of(db: Session, import_id: str) -> bytes | None:
    db.rollback()
    return db.scalar(select(StatementImport.content).where(StatementImport.id == uuid.UUID(import_id)))


def in_thread(run: Callable[[], object]) -> tuple[threading.Thread, list[object]]:
    results: list[object] = []

    def work() -> None:
        try:
            results.append(run())
        except BaseException as error:
            results.append(error)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread, results


def finish(*threads: threading.Thread) -> None:
    for thread in threads:
        thread.join(15)
        assert not thread.is_alive(), "still waiting"


# The five simulator layouts


def as_text(layout: int, text: str) -> str:
    if layout == 2:
        text = text.translate(layouts.LATIN_DIGITS).encode("cp1256", errors="replace").decode("cp1256")
    return " ".join(text.split())


@pytest.mark.parametrize("layout", [1, 2, 3, 4, 5])
def test_every_simulator_layout_is_imported_completely_and_only_once(
    layout: int, statements: Statements, db: Session
) -> None:
    scenario = simulator.generate(7, 300)
    content = layouts.LAYOUTS[layout].render(scenario.transactions)
    answers = json.loads(answer_files.answers_json(scenario, layout))["transactions"]

    uploaded = statements.upload(content, answer_files.statement_name(layout)).json()
    mapping = uploaded["suggested_mapping"]
    assert mapping["header_row"] == layouts.LAYOUTS[layout].first_line - 2
    assert uploaded["date_ambiguous"] is False
    import_id = uploaded["import"]["id"]

    preview = statements.preview(import_id, mapping).json()
    assert (preview["valid_rows"], preview["duplicate_rows"], preview["bad_rows"]) == (300, 0, [])
    assert preview["warnings"] == []
    assert [(row["line"], row["amount"], row["direction"]) for row in preview["rows"]] == [
        (answer["line"], answer["amount"], answer["direction"]) for answer in answers[:20]
    ]

    assert statements.start(import_id, mapping).status_code == 200
    statements.run_jobs()
    assert counts(statements.get(import_id)) == ("done", 300, 300, 0, 0)

    def moment(value: datetime) -> datetime:
        local = value.astimezone(AMMAN)
        return local if layout == 1 else local.replace(hour=0, minute=0)

    expected = Counter(
        (
            moment(row.booked_at),
            row.amount,
            row.direction,
            as_text(layout, row.sender_name),
            as_text(layout, row.note),
            row.bank_reference if layout != 5 else None,
        )
        for row in scenario.transactions
    )
    found = Counter(
        (
            row.booked_at.astimezone(AMMAN),
            row.amount,
            row.direction,
            as_text(layout, row.sender_name),
            as_text(layout, row.note),
            row.bank_reference,
        )
        for row in stored(db)
    )
    assert found == expected
    assert sorted(f"{row.amount}" for row in stored(db)) == sorted(answer["amount"] for answer in answers)

    again = statements.new(content)
    preview = statements.preview(again, mapping).json()
    assert (preview["valid_rows"], preview["duplicate_rows"], preview["warnings"]) == (0, 300, [])
    assert statements.start(again, mapping).status_code == 200
    statements.run_jobs()
    assert counts(statements.get(again)) == ("done", 300, 0, 300, 0)
    assert len(stored(db)) == 300


# No money twice


def test_overlapping_statements_give_every_transfer_once(statements: Statements, db: Session) -> None:
    lines = [f"{day:02}/10/2026,{day}.000,Payer {day},note," for day in range(1, 11)]
    assert counts(statements.load(csv(*lines[:6]))) == ("done", 6, 6, 0, 0)
    assert counts(statements.load(csv(*lines[3:]))) == ("done", 7, 4, 3, 0)
    assert sum(row.amount for row in stored(db)) == 55


def test_identical_rows_are_all_kept_and_later_ones_are_added(statements: Statements, db: Session) -> None:
    line = "01/10/2026,5.000,Sami,fee,"
    assert counts(statements.load(csv(line, line))) == ("done", 2, 2, 0, 0)
    assert counts(statements.load(csv(line))) == ("done", 1, 0, 1, 0)
    assert counts(statements.load(csv(line, line, line))) == ("done", 3, 1, 2, 0)
    assert len(stored(db)) == 3


def test_a_transfer_and_its_fee_can_share_a_bank_reference(statements: Statements, db: Session) -> None:
    lines = [
        "01/10/2026,-50.000,,Transfer,FT9",
        "01/10/2026,-0.250,,Fee,FT9",
        "01/11/2026,-50.000,,Order,FT9",
    ]
    assert counts(statements.load(csv(*lines))) == ("done", 3, 3, 0, 0)
    assert counts(statements.load(csv(*reversed(lines), ""))) == ("done", 3, 0, 3, 0)


def test_the_same_file_with_other_columns_is_refused(statements: Statements, db: Session) -> None:
    content = csv("01/10/2026,5.000,Sami,fee,FT1")
    statements.load(content)
    other = statements.new(content)
    without = {**MAPPING, "reference": None}
    assert statements.preview(other, without).json()["warnings"] == ["may_repeat"]
    assert code(statements.start(other, without)) == (409, "already_imported")
    assert statements.get(other)["status"] == "uploaded"
    assert statements.start(other).status_code == 200
    statements.run_jobs()
    assert len(stored(db)) == 1


def test_the_same_transfers_in_another_layout_warn(statements: Statements) -> None:
    scenario = simulator.generate(3, 40)
    first = layouts.LAYOUTS[1].render(scenario.transactions)
    statements.load(first, statements.upload(first).json()["suggested_mapping"])
    second = statements.upload(layouts.LAYOUTS[5].render(scenario.transactions)).json()
    preview = statements.preview(second["import"]["id"], second["suggested_mapping"]).json()
    assert "may_repeat" in preview["warnings"]


def test_a_day_that_was_cut_warns(statements: Statements) -> None:
    today = datetime.now(AMMAN).strftime("%d/%m/%Y")
    unfinished = statements.new(csv(f"{today},5.000,Sami,fee,"))
    assert statements.preview(unfinished).json()["warnings"] == ["partial_day"]
    with_reference = statements.new(csv(f"{today},5.000,Sami,fee,FT1"))
    assert statements.preview(with_reference).json()["warnings"] == []

    statements.load(csv("01/10/2026,5.000,Sami,morning,", "01/10/2026,6.000,Rami,morning,"))
    rest = statements.new(csv("01/10/2026,7.000,Huda,evening,", "02/10/2026,8.000,Huda,x,"))
    assert statements.preview(rest).json()["warnings"] == ["partial_day"]


def test_another_organisation_has_its_own_transactions(
    client: TestClient, make: Factory, statements: Statements, db: Session
) -> None:
    content = csv("01/10/2026,5.000,Sami,fee,FT1")
    first = statements.load(content)
    organisation = make.organisation()
    other = Statements(make.caller(client, make.member(organisation)), organisation, statements.run_jobs)
    assert counts(other.load(content)) == ("done", 1, 1, 0, 0)
    assert len(stored(db)) == 2
    for response in (
        other.caller.get(f"{other.base}/{first['id']}"),
        other.preview(first["id"]),
        other.start(first["id"]),
        other.cancel(first["id"]),
        other.caller.get(other.base, params={"cursor": first["id"]}),
    ):
        assert code(response) == (404, "not_found")


def test_two_imports_of_one_file_at_the_same_moment_add_it_once(
    statements: Statements, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = [f"{1 + n % 28:02}/10/2026,{1 + n}.000,Payer,note,FT{n}" for n in range(1500)]
    ids = [statements.new(csv(*lines)), statements.new(csv(*reversed(lines)))]
    for import_id in ids:
        assert statements.start(import_id).status_code == 200
    together = threading.Barrier(2, timeout=10)
    insert = service._insert

    def insert_together(*args: Any) -> int:
        together.wait()
        return insert(*args)

    monkeypatch.setattr(service, "_insert", insert_together)
    threads = [in_thread(run_next_job) for _ in ids]
    finish(*(thread for thread, _ in threads))
    assert [results for _, results in threads] == [[True], [True]]
    statements.run_jobs()
    done = [statements.get(import_id) for import_id in ids]
    assert {statement["status"] for statement in done} == {"done"}
    assert sum(statement["imported_rows"] for statement in done) == 1500
    assert sum(statement["duplicate_rows"] for statement in done) == 1500
    assert len(stored(db)) == 1500


def test_two_starts_with_different_columns_cannot_both_win(statements: Statements, db: Session) -> None:
    content = csv("01/10/2026,5.000,Sami,fee,FT1")
    ids = [statements.new(content), statements.new(content)]
    choices = [MAPPING, {**MAPPING, "reference": None}]
    together = threading.Barrier(2, timeout=10)

    def start(index: int) -> int:
        together.wait()
        return statements.start(ids[index], choices[index]).status_code

    threads = [in_thread(lambda index=index: start(index)) for index in (0, 1)]  # type: ignore[misc]
    finish(*(thread for thread, _ in threads))
    assert sorted(str(results[0]) for _, results in threads) == ["200", "409"]
    statements.run_jobs()
    assert len(stored(db)) == 1


# Cancel, crash and clean-up


def test_an_import_can_be_cancelled_before_it_runs(statements: Statements, db: Session) -> None:
    waiting = statements.new(csv("01/10/2026,5.000,Sami,fee,"))
    assert statements.cancel(waiting).json()["status"] == "cancelled"
    assert statements.cancel(waiting).json()["status"] == "cancelled"
    assert code(statements.start(waiting)) == (409, "import_not_open")
    assert code(statements.preview(waiting)) == (409, "import_not_open")

    queued = statements.new(csv("01/10/2026,5.000,Sami,fee,"))
    statements.start(queued)
    assert code(statements.start(queued)) == (409, "import_not_open")
    assert statements.cancel(queued).json()["status"] == "cancelled"
    statements.run_jobs()
    assert statements.get(queued)["status"] == "cancelled"
    assert stored(db) == []
    assert content_of(db, waiting) is content_of(db, queued) is None
    cancelled = select(func.count()).where(AuditEvent.action == "import.cancelled")
    assert db.scalar(cancelled) == 2


def test_a_finished_import_cannot_be_cancelled_and_its_file_is_gone(
    statements: Statements, db: Session
) -> None:
    done = statements.load(csv("01/10/2026,5.000,Sami,fee,"))
    assert done["finished_at"]
    assert code(statements.cancel(done["id"])) == (409, "import_not_open")
    assert content_of(db, done["id"]) is None
    assert len(stored(db)) == 1


@pytest.fixture
def paused_worker(
    statements: Statements, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[threading.Event, threading.Event]]:
    """The worker stops after it inserted the rows, until the second event is set."""
    reached, go_on = threading.Event(), threading.Event()
    insert = service._insert

    def pause(*args: Any) -> int:
        count = insert(*args)
        reached.set()
        assert go_on.wait(15)
        return count

    monkeypatch.setattr(service, "_insert", pause)
    yield reached, go_on
    go_on.set()


def test_cancelling_a_running_import_waits_and_never_leaves_half_of_it(
    statements: Statements, db: Session, paused_worker: tuple[threading.Event, threading.Event]
) -> None:
    reached, go_on = paused_worker
    import_id = statements.new(csv("01/10/2026,5.000,Sami,fee,", "02/10/2026,5.000,Sami,fee,"))
    statements.start(import_id)
    worker, _ = in_thread(run_next_job)
    assert reached.wait(10)
    assert statements.get(import_id)["status"] == "running"
    assert stored(db) == []
    cancelling, answers = in_thread(lambda: statements.cancel(import_id))
    cancelling.join(0.4)
    assert cancelling.is_alive()
    go_on.set()
    finish(worker, cancelling)
    [answer] = answers
    assert isinstance(answer, Response)
    assert code(answer) == (409, "import_not_open")
    assert counts(statements.get(import_id)) == ("done", 2, 2, 0, 0)
    assert len(stored(db)) == 2


def test_a_cancel_just_before_the_worker_takes_the_row_wins(
    statements: Statements, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import_id = statements.new(csv("01/10/2026,5.000,Sami,fee,"))
    statements.start(import_id)
    lock = service._lock_for_job

    def cancel_first(*args: Any) -> StatementImport | None:
        assert statements.cancel(import_id).json()["status"] == "cancelled"
        return lock(*args)

    monkeypatch.setattr(service, "_lock_for_job", cancel_first)
    statements.run_jobs()
    assert statements.get(import_id)["status"] == "cancelled"
    assert stored(db) == []


def test_a_worker_that_dies_in_the_middle_loses_nothing_and_repeats_nothing(
    statements: Statements, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import_id = statements.new(csv("01/10/2026,5.000,Sami,fee,", "02/10/2026,5.000,Sami,fee,"))
    statements.start(import_id)
    insert = service._insert

    def die(*args: Any) -> int:
        insert(*args)
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(service, "_insert", die)
        with pytest.raises(SystemExit):
            run_next_job()
    assert stored(db) == []
    assert content_of(db, import_id)
    assert statements.run_jobs() == 0  # the lease is still valid

    past = datetime.now(UTC) - timedelta(minutes=5)
    db.execute(update(Job).where(Job.type == "run_import").values(leased_until=past))
    db.commit()
    statements.run_jobs()
    assert counts(statements.get(import_id)) == ("done", 2, 2, 0, 0)
    assert len(stored(db)) == 2
    assert content_of(db, import_id) is None
    finished = select(func.count()).where(AuditEvent.action == "import.finished")
    assert db.scalar(finished) == 1


def test_a_second_run_of_the_same_job_changes_nothing(statements: Statements, db: Session) -> None:
    done = statements.load(csv("01/10/2026,5.000,Sami,fee,"))
    db.execute(update(Job).where(Job.type == "run_import").values(status="queued", attempts=1))
    db.commit()
    statements.run_jobs()
    assert statements.get(done["id"]) == done


def test_a_file_that_fails_in_the_worker_is_reported_and_deleted(statements: Statements, db: Session) -> None:
    import_id = statements.new(csv("01/10/2026,5.000,Sami,fee,"))
    statements.start(import_id)
    broken = {**MAPPING, "header_row": 9}
    db.execute(update(StatementImport).values(mapping=broken))
    db.commit()
    statements.run_jobs()
    failed = statements.get(import_id)
    assert (failed["status"], failed["error"]) == ("failed", "invalid_mapping")
    assert content_of(db, import_id) is None


@pytest.mark.parametrize(
    ("status", "result", "error"),
    [("uploaded", "cancelled", None), ("running", "failed", "import_expired")],
)
def test_an_abandoned_file_is_deleted_after_a_day(
    status: str, result: str, error: str | None, statements: Statements, db: Session
) -> None:
    import_id = statements.new(csv("01/10/2026,5.000,Sami,fee,"))
    job = db.scalars(select(Job).where(Job.type == "expire_import")).one()
    assert timedelta(hours=23) < job.run_after - datetime.now(UTC) <= timedelta(hours=24)
    db.execute(update(StatementImport).values(status=status))
    db.execute(update(Job).values(run_after=datetime.now(UTC) - timedelta(minutes=1)))
    db.commit()
    statements.run_jobs()
    expired = statements.get(import_id)
    assert (expired["status"], expired["error"]) == (result, error)
    assert content_of(db, import_id) is None


def test_the_expiry_job_leaves_a_finished_import_alone(statements: Statements, db: Session) -> None:
    done = statements.load(csv("01/10/2026,5.000,Sami,fee,"))
    db.execute(update(Job).values(run_after=datetime.now(UTC) - timedelta(minutes=1)))
    db.commit()
    assert statements.run_jobs() == 1
    assert statements.get(done["id"]) == done


# Limits and bad input


def test_only_five_unfinished_uploads_keep_their_file(statements: Statements, db: Session) -> None:
    ids = [statements.new(csv(f"01/10/2026,{n}.000,Sami,fee,")) for n in range(1, 8)]
    assert [statements.get(import_id)["status"] for import_id in ids] == ["cancelled"] * 2 + ["uploaded"] * 5
    kept = select(func.count()).where(StatementImport.content.is_not(None))
    assert db.scalar(kept) == 5


@pytest.mark.usefixtures("frozen_limits")
def test_uploads_are_limited_per_hour(statements: Statements, db: Session) -> None:
    for _ in range(30):
        hit(db, f"import-upload:{statements.caller.user_id}", 30, timedelta(hours=1))
    refused = statements.upload(csv("01/10/2026,5.000,Sami,fee,"))
    assert code(refused) == (429, "rate_limited")
    assert int(refused.headers["retry-after"]) > 0


def test_a_file_over_five_megabytes_is_refused(statements: Statements, db: Session) -> None:
    line = b"01/10/2026,5.000,Sami,fee,\n"
    exact = csv() + line * ((MAX_FILE_BYTES - 100) // len(line))
    too_large = exact + b"\n" * (MAX_FILE_BYTES + 1 - len(exact))
    assert code(statements.upload(too_large)) == (413, "file_too_large")
    assert code(statements.upload(b"x" * (7 * 1024 * 1024))) == (413, "file_too_large")

    def chunks() -> Iterator[bytes]:
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
        for _ in range(7):
            yield b"x" * (1024 * 1024)
        yield b"\r\n--b--\r\n"

    headers = {"content-type": "multipart/form-data; boundary=b"}
    without_length = statements.caller.post(statements.base, content=chunks(), headers=headers)
    assert code(without_length) == (413, "file_too_large")
    assert db.scalar(select(func.count()).select_from(StatementImport)) == 0


def test_the_largest_statement_is_imported_in_time(statements: Statements, db: Session) -> None:
    lines = [
        f"{1 + n % 28:02}/10/2026,{1 + n % 90}.500,Payer {n},Workshop fee {n},FT{n:08}"
        for n in range(MAX_ROWS)
    ]
    assert code(statements.upload(csv(*lines, "01/11/2026,1.000,a,b,c"))) == (422, "too_many_rows")
    started = time.perf_counter()
    assert counts(statements.load(csv(*lines))) == ("done", MAX_ROWS, MAX_ROWS, 0, 0)
    seconds = time.perf_counter() - started
    assert seconds < 20, f"{seconds:.1f} s"


@pytest.mark.parametrize(
    "request_options",
    [
        {"json": {"file": "x"}},
        {"data": {"file": "x"}},
        {"files": {"other": ("a.csv", b"a,b")}},
        {"files": [("file", ("a.csv", b"a,b")), ("file", ("b.csv", b"a,b"))]},
        {"content": b"--b", "headers": {"content-type": "multipart/form-data; boundary=b"}},
        {"content": b"x", "headers": {"content-type": "multipart/form-data"}},
    ],
    ids=["json", "text-field", "other-name", "two-files", "cut-body", "no-boundary"],
)
def test_an_upload_without_exactly_one_file_is_refused(
    request_options: dict[str, Any], statements: Statements
) -> None:
    assert code(statements.caller.post(statements.base, **request_options)) == (422, "invalid_input")


def test_a_hostile_file_is_refused_and_nothing_is_kept(statements: Statements, db: Session) -> None:
    assert code(statements.upload(b"\x89PNG\x00\x00")) == (422, "unsupported_file")
    assert code(statements.upload(b"PK\x03\x04broken", "statement.csv")) == (422, "unreadable_file")
    assert code(statements.upload(b"")) == (422, "empty_file")
    assert db.scalar(select(func.count()).select_from(StatementImport)) == 0


def test_a_start_with_a_bad_mapping_changes_nothing(statements: Statements, db: Session) -> None:
    import_id = statements.new(csv("01/10/2026,5.000,Sami,fee,FT1"))
    for changes, expected in (
        ({"amount": None}, "invalid_input"),
        ({"amount": 0}, "invalid_input"),
        ({"amount": 30}, "invalid_mapping"),
        ({"header_row": 1}, "invalid_mapping"),
        ({"header_row": 7}, "invalid_mapping"),
    ):
        assert code(statements.start(import_id, {**MAPPING, **changes}, "Layout")) == (422, expected)
    assert statements.get(import_id)["status"] == "uploaded"
    assert db.scalar(select(func.count()).select_from(LayoutProfile)) == 0
    assert statements.start(import_id).status_code == 200


def test_bad_rows_are_listed_and_the_valid_ones_are_imported(statements: Statements, db: Session) -> None:
    content = csv(
        "01/10/2026,5.000,Sami,fee,", "31/02/2026,5.000,Sami,fee,", "01/10/2026,five,Sami,fee,", ",,,Closing,"
    )
    preview = statements.preview(statements.new(content)).json()
    assert preview["bad_rows"] == [
        {"line": 3, "reason": "bad_date"},
        {"line": 4, "reason": "bad_amount"},
        {"line": 5, "reason": "bad_date"},
    ]
    assert counts(statements.load(content)) == ("done", 4, 1, 0, 3)
    [row] = stored(db)
    assert (row.amount, row.sender_name, row.booked_at) == (
        Decimal("5.000"),
        "Sami",
        datetime(2026, 9, 30, 21, tzinfo=UTC),
    )


def test_money_going_out_without_a_minus_sign_never_pays(
    statements: Statements, make: Factory, db: Session
) -> None:
    request = make.request(make.collection(statements.organisation), "15.000")
    day = (datetime.now(AMMAN) - timedelta(days=1)).strftime("%d/%m/%Y")
    content = csv(f"{day},15.000,DR,Refund {request.reference}", header="Date,Amount,Type,Note")
    uploaded = statements.upload(content).json()
    assert uploaded["suggested_mapping"] is None
    mapping = {**MAPPING, "sender": None, "reference": None}
    import_id = uploaded["import"]["id"]
    preview = statements.preview(import_id, mapping).json()
    assert preview["bad_rows"] == [{"line": 2, "reason": "direction_unclear"}]
    assert statements.start(import_id, mapping).status_code == 200
    statements.run_jobs()
    assert stored(db) == []
    assert db.scalar(select(func.count()).select_from(Allocation)) == 0


# Saved layouts


def test_a_saved_layout_is_recognised_by_its_header(
    client: TestClient, make: Factory, statements: Statements
) -> None:
    unclear = "01/02/2026,5.000,Sami,fee,FT1"
    first = statements.upload(csv(unclear)).json()
    assert first["date_ambiguous"] is True
    assert first["layout"] is None
    mapping = {**MAPPING, "date_format": "MDY", "sender": 3, "note": 2}
    assert statements.start(first["import"]["id"], mapping, " My bank ").status_code == 200

    second = statements.upload(b"Title\n" + csv("03/04/2026,5.000,Sami,fee,FT2")).json()
    assert second["layout"]["name"] == "My bank"
    assert second["date_ambiguous"] is False
    assert second["suggested_mapping"] == {**mapping, "header_row": 1}

    organisation = make.organisation()
    other = Statements(make.caller(client, make.member(organisation)), organisation, statements.run_jobs)
    assert other.upload(csv(unclear)).json()["layout"] is None


def test_a_saved_layout_is_not_trusted_when_the_dates_say_otherwise(statements: Statements) -> None:
    import_id = statements.new(csv("01/02/2026,5.000,Sami,fee,FT1"))
    statements.start(import_id, {**MAPPING, "date_format": "MDY"}, "My bank")
    changed = statements.upload(csv("13/02/2026,5.000,Sami,fee,FT2")).json()
    assert changed["layout"] is None
    assert changed["suggested_mapping"]["date_format"] == "DMY"


def test_saving_a_layout_again_replaces_it(statements: Statements, db: Session) -> None:
    for name, day in (("Old", 1), ("New", 2)):
        import_id = statements.new(csv(f"0{day}/10/2026,5.000,Sami,fee,"))
        assert statements.start(import_id, name=name).status_code == 200
    db.rollback()
    assert [layout.name for layout in db.scalars(select(LayoutProfile))] == ["New"]


# Reading the list


def test_a_viewer_sees_the_list_but_cannot_import(
    client: TestClient, make: Factory, statements: Statements
) -> None:
    done = statements.load(csv("01/10/2026,5.000,Sami,fee,"))
    viewer = Statements(
        make.caller(client, make.member(statements.organisation, "viewer")),
        statements.organisation,
        lambda: 0,
    )
    assert [item["id"] for item in viewer.caller.get(viewer.base).json()["items"]] == [done["id"]]
    for response in (
        viewer.upload(csv()),
        viewer.preview(done["id"]),
        viewer.start(done["id"]),
        viewer.cancel(done["id"]),
    ):
        assert code(response) == (403, "forbidden")


def test_the_list_is_paged_newest_first(statements: Statements, make: Factory) -> None:
    made = [str(make.statement(statements.organisation).id) for _ in range(45)]
    found: list[str] = []
    cursor = None
    for _ in range(3):
        page = statements.caller.get(statements.base, params={"cursor": cursor} if cursor else {}).json()
        found += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
    assert cursor is None
    assert found == made[::-1]


def test_no_name_or_note_reaches_the_audit_log(statements: Statements, db: Session) -> None:
    statements.load(csv("01/10/2026,5.000,Secret Payer,private note,FT1"))
    db.rollback()
    events = db.scalars(select(AuditEvent).order_by(AuditEvent.position)).all()
    assert [event.action for event in events] == ["import.started", "import.finished"]
    text = json.dumps([[event.before, event.after] for event in events])
    assert "Secret" not in text
    assert "private" not in text
