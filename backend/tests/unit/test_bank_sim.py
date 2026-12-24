"""The simulator itself: a wrong answer key would make the benchmark worthless."""

import csv
import hashlib
import io
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from importlib import import_module
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook

from app.matching.reference import check_character, find_codes, is_valid

BANK_SIM = Path(__file__).parents[3] / "bank-sim"
sys.path.append(str(BANK_SIM))
files = import_module("bank_sim.files")
simulator = import_module("bank_sim.generate")
layouts = import_module("bank_sim.layouts")
Label, generate, LAYOUTS = simulator.Label, simulator.generate, layouts.LAYOUTS

LATIN = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
AMMAN = simulator.AMMAN


def _digest(folder: Path) -> dict[str, str]:
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.iterdir()}


@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_same_seed_gives_the_same_bytes_in_another_process(layout: int, tmp_path: Path) -> None:
    results = []
    for hash_seed in ("1", "2"):
        out = tmp_path / hash_seed
        command = [sys.executable, "-m", "bank_sim", "statement", "--seed", "7", "--count", "60"]
        subprocess.run(
            [*command, "--layout", str(layout), "--out", str(out)],
            cwd=BANK_SIM,
            env=os.environ | {"PYTHONHASHSEED": hash_seed},
            check=True,
            capture_output=True,
            timeout=60,
        )
        results.append(_digest(out))
    assert results[0] == results[1]
    assert set(results[0]) == {files.statement_name(layout), "answers.json", "payers.csv"}


def test_another_seed_gives_another_statement() -> None:
    assert generate(1, 50).transactions != generate(2, 50).transactions


@pytest.mark.parametrize("count", [1, 2, 30, 501])
def test_the_count_is_exact_and_answers_belong_to_their_rows(count: int) -> None:
    scenario = generate(3, count)
    assert len(scenario.transactions) == len(scenario.answers) == count
    assert [a.transaction_id for a in scenario.answers] == [t.id for t in scenario.transactions]
    assert all(a.booked_at <= b.booked_at for a, b in pairwise(scenario.transactions))


def test_a_small_statement_shows_every_situation() -> None:
    assert {answer.scenario for answer in generate(1, 30).answers} == set(Label)


def test_every_answer_can_be_checked_against_its_row() -> None:
    scenario = generate(11, 4000)
    requests = {request.id: request for request in scenario.requests}
    assert len({r.reference for r in scenario.requests}) == len(requests)
    income = [t for t in scenario.transactions if t.direction == "in"]
    uses = Counter(code for t in income for code in find_codes(t.note))

    for transaction, answer in zip(scenario.transactions, scenario.answers, strict=True):
        owners = [requests[expected.request_id] for expected in answer.expected]
        written = find_codes(transaction.note)
        assert transaction.amount > 0
        assert sum((e.amount for e in answer.expected), Decimal()) in (0, transaction.amount)
        if answer.auto_confirm_allowed:
            (owner,) = owners
            assert owner.state == "open"
            assert written == [owner.reference]
            assert transaction.amount == owner.due
            assert uses[owner.reference] == 1
        match answer.scenario:
            case Label.CLEAN:
                assert answer.auto_confirm_allowed
            case Label.CODE_TYPO | Label.MISSING_CODE | Label.TRUNCATED_NOTE:
                assert written == []
                assert transaction.amount == owners[0].due
            case Label.WRONG_AMOUNT:
                assert written == [owners[0].reference]
                assert transaction.amount != owners[0].due
            case Label.SEVERAL_PEOPLE:
                assert written == [owner.reference for owner in owners]
                assert len(owners) > 1
            case Label.INSTALMENTS:
                assert transaction.amount < owners[0].due
            case Label.LATE:
                assert transaction.booked_at >= owners[0].closes_at
            case Label.CANCELLED:
                assert owners[0].state == "cancelled"
            case Label.UNRELATED:
                assert owners == []
                assert not {r.reference for r in scenario.requests} & set(written)
            case Label.OUTGOING:
                assert owners == []
                assert transaction.direction == "out"


def test_the_two_rows_of_instalments_add_up() -> None:
    scenario = generate(5, 2000)
    due = {request.id: request.due for request in scenario.requests}
    paid: Counter[Any] = Counter()
    for answer in scenario.answers:
        if answer.scenario == Label.INSTALMENTS:
            paid[answer.expected[0].request_id] += answer.expected[0].amount
    assert paid
    assert all(due[request_id] == amount for request_id, amount in paid.items())


def _read(layout: int, content: bytes) -> list[list[Any]]:
    if LAYOUTS[layout].extension == "xlsx":
        sheet = load_workbook(io.BytesIO(content)).active
        assert sheet is not None
        return [list(row) for row in sheet.iter_rows(values_only=True)]
    encoding, delimiter = {1: ("utf-8", ","), 2: ("cp1256", ";"), 4: ("utf-16", "\t")}[layout]
    return list(csv.reader(io.StringIO(content.decode(encoding), newline=""), delimiter=delimiter))


def _amount(text: str) -> Decimal:
    return Decimal((text or "0").translate(LATIN).replace(",", ""))


@pytest.mark.parametrize("layout", LAYOUTS)
def test_each_layout_holds_every_row_with_its_date_amount_and_note(layout: int) -> None:
    transactions = generate(4, 300).transactions
    rows = _read(layout, LAYOUTS[layout].render(transactions))
    first = LAYOUTS[layout].first_line
    assert [cell for cell in rows[first - 2] if cell] == LAYOUTS[layout].header
    assert len(rows) == first - 1 + len(transactions)

    dates = {1: "%Y-%m-%d %H:%M", 2: "%d/%m/%Y", 3: "%d/%m/%Y", 4: "%Y/%m/%d"}
    for row, transaction in zip(rows[first - 1 :], transactions, strict=True):
        day = (
            row[0]
            if layout == 5
            else datetime.strptime(row[0].translate(LATIN), dates[layout]).replace(tzinfo=AMMAN)
        )
        assert day.date() == transaction.booked_at.astimezone(AMMAN).date()

        signed = transaction.amount if transaction.direction == "in" else -transaction.amount
        if layout == 5:
            assert Decimal(str(row[3])) == signed
        elif layout in (2, 3):
            assert _amount(row[4]) - _amount(row[5]) == signed
        else:
            assert _amount(row[4]) == signed

        note = (row[2] if layout == 5 else row[3]) or ""
        assert find_codes(note) == find_codes(transaction.note)
        assert (transaction.bank_reference in row) == (layout != 5)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_answer_key_points_to_the_right_line_of_the_file(layout: int) -> None:
    scenario = generate(6, 80)
    rows = _read(layout, LAYOUTS[layout].render(scenario.transactions))
    key = json.loads(files.answers_json(scenario, layout))
    assert len(key["transactions"]) == 80
    for answer, transaction in zip(key["transactions"], scenario.transactions, strict=True):
        row = rows[answer["line"] - 1]
        assert transaction.sender_name in row
        assert answer["id"] == str(transaction.id)
        assert answer["amount"] == f"{transaction.amount:.3f}"


CODES = [f"TQ-{body}{check_character(body)}" for body in ("7K3M9", "4RW8D", "HN52V", "B6J9S")]


def _payers_file(folder: Path, header: str, *lines: str) -> Path:
    path = folder / "payers.csv"
    path.write_text("\n".join([header, *lines]), encoding="utf-8-sig")
    return path


@pytest.mark.parametrize("header", ["name,code,amount", "Payer_Name,Reference,Amount_Due"])
def test_payers_of_an_app_keep_their_codes_and_amounts(header: str, tmp_path: Path) -> None:
    path = _payers_file(tmp_path, header, *(f"سارة منصور,{code},20.000" for code in CODES))
    payers = files.read_payers(path)
    scenario = generate(1, 40, payers=payers, start=date(2026, 12, 1))

    assert {r.reference for r in scenario.requests} == set(CODES)
    assert {r.state for r in scenario.requests} == {"open"}
    assert len(scenario.transactions) == 40
    impossible = {Label.LATE, Label.CANCELLED, Label.REPEATED_NAME}
    assert not impossible & {answer.scenario for answer in scenario.answers}
    begin = datetime(2026, 12, 1, tzinfo=AMMAN).astimezone(UTC)
    assert all(begin <= t.booked_at < begin + timedelta(days=60) for t in scenario.transactions)


def test_payers_who_already_paid_something_are_left_out(tmp_path: Path) -> None:
    states = ("paid", "unpaid", "partial", "cancelled")
    lines = [f"{code},سارة,20.000,{state}" for code, state in zip(CODES, states, strict=True)]
    path = _payers_file(tmp_path, "Reference,Payer name,Amount due (JOD),Status", *lines)
    assert [payer.code for payer in files.read_payers(path)] == [CODES[1]]
    with pytest.raises(ValueError, match="nobody"):
        files.read_payers(_payers_file(tmp_path, "Reference,Payer name,Amount due (JOD),Status", lines[0]))


@pytest.mark.parametrize(
    ("header", "line"),
    [
        ("name,code", f"سارة,{CODES[0]}"),
        ("name,code,amount", ""),
        ("name,code,amount", f"سارة,{CODES[0]},abc"),
        ("name,code,amount", f"سارة,{CODES[0]},NaN"),
        ("name,code,amount", f"سارة,{CODES[0]},1.0001"),
        ("name,code,amount", f",{CODES[0]},20.000"),
    ],
)
def test_a_bad_payers_file_is_refused(header: str, line: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"payers file|line 2"):
        files.read_payers(_payers_file(tmp_path, header, line))


def test_impossible_payers_are_refused() -> None:
    payer = simulator.Payer("سارة", CODES[0], Decimal(20))
    wrong = simulator.Payer("سارة", CODES[0][:-1] + "0", Decimal(20))
    assert not is_valid(wrong.code)
    for payers in ([payer, payer], [wrong], [simulator.Payer("سارة", CODES[0], Decimal("0.001"))]):
        with pytest.raises(ValueError, match=r"same code|needs a valid code"):
            generate(1, 10, payers=payers)
    with pytest.raises(ValueError, match="at least 1"):
        generate(1, 0)
