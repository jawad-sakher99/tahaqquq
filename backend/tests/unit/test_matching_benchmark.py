"""The gates of section 5 of the plan. bank-sim is a separate folder, so it is loaded by path."""

import sys
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

sys.path.append(str(Path(__file__).parents[3] / "bank-sim"))
benchmark = import_module("bank_sim.benchmark")
simulator = import_module("bank_sim.generate")
Label = simulator.Label


@pytest.mark.parametrize("seed", [1, 2, 3, 20261224])
def test_the_engine_passes_every_gate_on_10000_transactions(seed: int) -> None:
    report = benchmark.run([seed], 10_000)
    assert sum(row.total() for row in report.rows.values()) == 10_000
    assert all(row.total() >= 50 for row in report.rows.values())
    assert report.wrong == 0
    assert report.allowed > 4000
    assert report.missed_clean == 0
    assert report.typo_share >= 95
    assert report.passed


def _score(change: Any) -> Any:
    scenario = simulator.generate(1, 500)
    report = benchmark.Report()
    for answer, decision in zip(scenario.answers, benchmark.decide(scenario), strict=True):
        report.add(answer, change(answer, decision))
    return report


def test_the_benchmark_accepts_the_unchanged_decisions() -> None:
    assert _score(lambda _, decision: decision).passed


@pytest.mark.parametrize("label", [Label.WRONG_AMOUNT, Label.MISSING_CODE, Label.DUPLICATE, Label.CODE_TYPO])
def test_the_benchmark_catches_an_engine_that_confirms_too_much(label: Any) -> None:
    report = _score(lambda a, d: replace(d, outcome="confirm") if a.scenario == label else d)
    assert report.wrong > 0
    assert not report.passed


def test_the_benchmark_catches_the_wrong_person_and_the_wrong_amount() -> None:
    stranger = simulator.generate(2, 1).requests[0].id
    for change in ({"request_id": stranger}, {"amount": simulator.FILS}):

        def wrong(answer: Any, decision: Any, change: Any = change) -> Any:
            if answer.scenario != Label.CLEAN:
                return decision
            return replace(decision, candidates=[replace(decision.candidates[0], **change)])

        report = _score(wrong)
        assert report.wrong == report.rows[Label.CLEAN].total() > 0
        assert not report.passed


def test_the_benchmark_catches_an_engine_that_is_too_careful() -> None:
    report = _score(lambda a, d: replace(d, outcome="review") if a.scenario == Label.CLEAN else d)
    assert report.wrong == 0
    assert report.missed_clean == report.rows[Label.CLEAN].total()
    assert not report.passed


def test_the_benchmark_catches_missing_typo_suggestions() -> None:
    report = _score(lambda a, d: replace(d, candidates=[]) if a.scenario == Label.CODE_TYPO else d)
    assert report.typo_share == 0
    assert not report.passed
