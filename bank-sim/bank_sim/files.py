"""The files that the commands and the page hand out."""

import csv
import io
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from bank_sim.generate import Payer, Scenario
from bank_sim.layouts import LAYOUTS

NAME = ("name", "payer_name", "payer name")
CODE = ("code", "reference")
AMOUNT = ("amount", "amount_due", "amount due (jod)")


def statement_name(layout: int) -> str:
    return f"statement-layout{layout}.{LAYOUTS[layout].extension}"


def payers_csv(scenario: Scenario) -> bytes:
    """The payers for the app's import. The app gives each of them its own code."""
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(["name", "phone", "email", "amount"])
    writer.writerows([r.payer_name, "", "", f"{r.amount_due:.3f}"] for r in scenario.requests)
    return out.getvalue().encode("utf-8-sig")


def answers_json(scenario: Scenario, layout: int) -> bytes:
    requests = {request.id: request for request in scenario.requests}
    first_line = LAYOUTS[layout].first_line
    document = {
        "seed": scenario.seed,
        "statement": statement_name(layout),
        "requests": [
            {
                "id": str(r.id),
                "reference": r.reference,
                "payer_name": r.payer_name,
                "amount_due": f"{r.amount_due:.3f}",
                "state": r.state,
            }
            for r in scenario.requests
        ],
        "transactions": [
            {
                "line": line,
                "id": str(t.id),
                "bank_reference": t.bank_reference if layout != 5 else None,
                "direction": t.direction,
                "amount": f"{t.amount:.3f}",
                "scenario": answer.scenario,
                "expected": [
                    {
                        "request_id": str(e.request_id),
                        "reference": requests[e.request_id].reference,
                        "amount": f"{e.amount:.3f}",
                    }
                    for e in answer.expected
                ],
                "auto_confirm_allowed": answer.auto_confirm_allowed,
            }
            for line, (t, answer) in enumerate(
                zip(scenario.transactions, scenario.answers, strict=True), start=first_line
            )
        ],
    }
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode()


def read_payers(path: Path) -> list[Payer]:
    """Reads the app's payers export: a CSV with a name, a code and an amount column, in any order.

    With a status column, only people who have paid nothing are read: the answer key needs the whole amount to be due.
    """
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        found = {(column or "").strip().lower(): column for column in reader.fieldnames or ()}
        columns = [next((found[n] for n in names if n in found), None) for names in (NAME, CODE, AMOUNT)]
        name, code, amount = columns
        if name is None or code is None or amount is None:
            raise ValueError("the payers file needs the columns name, code and amount")
        status = found.get("status")
        payers = []
        for row in reader:
            if status is not None and row[status] != "unpaid":
                continue
            try:
                due = Decimal((row[amount] or "").strip())
                if not due.is_finite() or due != due.quantize(Decimal("0.001")):
                    raise InvalidOperation
            except InvalidOperation:
                raise ValueError(
                    f"line {reader.line_num}: the amount is not a number with 3 decimals"
                ) from None
            if not (row[name] or "").strip():
                raise ValueError(f"line {reader.line_num}: the name is empty")
            payers.append(Payer(row[name].strip(), (row[code] or "").strip(), due))
    if not payers:
        raise ValueError("the payers file has nobody who still has to pay")
    return payers
