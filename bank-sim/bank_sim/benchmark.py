"""Runs the matching engine over generated statements and compares every decision with the answer key.

The only module of the simulator that knows the engine. The answers are made in `generate`, without it.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.matching import engine

from bank_sim.generate import Answer, Label, Scenario, generate

TYPO_GATE = 95
RESULTS = ("confirmed", "wrong", "right_shown", "right_missing", "unmatched")


@dataclass
class Report:
    rows: dict[Label, Counter[str]] = field(default_factory=lambda: {label: Counter() for label in Label})
    rules: dict[Label, Counter[str]] = field(default_factory=lambda: {label: Counter() for label in Label})
    allowed: int = 0

    def add(self, answer: Answer, decision: engine.Decision) -> None:
        self.rows[answer.scenario][_result(answer, decision)] += 1
        self.rules[answer.scenario][decision.rule] += 1
        self.allowed += answer.auto_confirm_allowed

    def total(self, result: str) -> int:
        return sum(row[result] for row in self.rows.values())

    @property
    def wrong(self) -> int:
        return self.total("wrong")

    @property
    def missed_clean(self) -> int:
        """Rows that should confirm by themselves and did not."""
        return self.allowed - self.total("confirmed")

    @property
    def typo_share(self) -> float:
        typos = self.rows[Label.CODE_TYPO]
        return 100 * typos["right_shown"] / max(typos.total(), 1)

    @property
    def passed(self) -> bool:
        return self.wrong == 0 and self.missed_clean == 0 and self.typo_share >= TYPO_GATE


def _result(answer: Answer, decision: engine.Decision) -> str:
    expected = {(e.request_id, e.amount) for e in answer.expected}
    if decision.outcome == "confirm":
        same = {(c.request_id, c.amount) for c in decision.candidates} == expected
        return "confirmed" if answer.auto_confirm_allowed and same else "wrong"
    if decision.outcome == "unmatched":
        return "unmatched"
    # For money that belongs to nobody, every suggestion is a false one.
    shown = {c.request_id for c in decision.candidates}
    return "right_shown" if expected and {e.request_id for e in answer.expected} <= shown else "right_missing"


def decide(scenario: Scenario) -> list[engine.Decision]:
    """One decision per transaction, in the order of the statement."""
    transactions = [
        engine.Transaction(t.id, t.amount, t.direction, t.booked_at, t.sender_name, t.note)
        for t in scenario.transactions
    ]
    requests = [
        engine.Request(r.id, r.reference, r.payer_name, r.due, r.state, r.opens_at, r.closes_at)
        for r in scenario.requests
    ]
    decisions = {d.transaction_id: d for d in engine.match(transactions, requests, engine.Config())}
    return [decisions[t.id] for t in scenario.transactions]


def run(seeds: Iterable[int], count: int) -> Report:
    report = Report()
    for seed in seeds:
        scenario = generate(seed, count)
        for answer, decision in zip(scenario.answers, decide(scenario), strict=True):
            report.add(answer, decision)
    return report


def as_markdown(report: Report) -> str:
    lines = [
        f"Engine version {engine.ENGINE_VERSION}",
        "",
        "| Situation | Rows | Confirmed | Wrongly confirmed | Review, right answer shown "
        "| Review, right answer not shown | Unmatched | Rules |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for label, row in report.rows.items():
        rules = ", ".join(f"{rule} {number}" for rule, number in sorted(report.rules[label].items()))
        numbers = " | ".join(str(row[result]) for result in RESULTS)
        lines.append(f"| `{label}` | {row.total()} | {numbers} | {rules} |")
    lines += [
        "",
        f"- Wrong automatic confirmations: {report.wrong} (gate: 0)",
        f"- Certain payments confirmed: {report.total('confirmed')} of {report.allowed} (gate: all)",
        f"- Typos with the right answer among the suggestions: {report.typo_share:.2f}% (gate: {TYPO_GATE}%)",
        f"- Result: {'passed' if report.passed else 'FAILED'}",
        "",
    ]
    return "\n".join(lines)
