# Bank simulator

Development only. It writes synthetic bank statements together with the correct answer for every row, so the import and
the matching rules can be checked. No name, payment or bank in it is real.

It uses the backend's virtualenv and takes only the code alphabet and check character from the app
(`app.matching.reference`). The answers never come from the matching engine: each one comes from how the row was made.
Only the `benchmark` command runs the engine, to compare it with those answers.

## Commands

Run them from `bank-sim/` with the Python of `backend/.venv`:

```
python -m bank_sim statement --seed 1 --count 200 --layout 2 --out DIR
python -m bank_sim serve --port 28100
python -m bank_sim benchmark --seeds 1 2 3 4 5 --count 10000
```

`statement` writes three files. `serve` offers the same three on http://127.0.0.1:28100.
`benchmark` prints a table and fails if a gate is missed. The results are in `docs/BENCHMARK.md`.

| File | Content |
|---|---|
| `statement-layoutN.*` | the statement to upload |
| `payers.csv` | the people who are expected to pay (`name,phone,email,amount`) |
| `answers.json` | for each line of the statement: situation, expected requests and amounts, and whether automatic confirmation is allowed |

The same seed, count, layout and start day give the same bytes on the same Python installation.

## Matching against a real collection in a local app

The app creates its own codes, so a statement has to be made after the payers exist:

1. Import `payers.csv` into an open collection.
2. Download the personal data of the collection as its owner. Any CSV with the columns `name`, `code` and `amount` works too.
3. `python -m bank_sim statement --payers payers-export.csv --start 2026-12-01 --out DIR`

`--start` is the first day of the 60-day statement. Choose it so that the collection is open on those days. If the file
has a `Status` column, only `unpaid` rows are used. Without one, every payer in it must be open and unpaid. Situations that need another state (late, cancelled, paid earlier) or two people with one
name are left out. When all payers are used, the remaining rows are unrelated income and outgoing payments.

## Layouts

| # | File | Particular |
|---|---|---|
| 1 | CSV, UTF-8, comma, English | one signed amount, `YYYY-MM-DD HH:MM` |
| 2 | CSV, Windows-1256, semicolon, Arabic | credit and debit columns, `DD/MM/YYYY` |
| 3 | XLSX, English | three title rows, credit and debit as text with thousands separators, `DD/MM/YYYY` |
| 4 | Text, UTF-16 with BOM, tab, Arabic | Arabic-Indic digits, one signed amount, `YYYY/MM/DD` |
| 5 | XLSX, Arabic | real date and number cells, no bank reference |

## Situations

Automatic confirmation is allowed only for a readable code with the exact amount that no other incoming row uses.

| Label | Row | Automatic |
|---|---|---|
| `clean` | valid code and exact amount; the code may have spaces, dashes, lower case, Arabic-Indic digits, O for 0, or I or L for 1 | yes |
| `code_typo` | one wrong character | no |
| `missing_code` | exact amount, no code | no |
| `wrong_amount` | valid code, less or more than due | no |
| `several_people` | two to four codes, the total of all | no |
| `instalments` | two rows with one code that add up to the amount due | no |
| `duplicate` | paid twice in this statement, or already paid before it | no |
| `late` | arrives after the collection closed | no |
| `unrelated` | belongs to no request; some notes look like a code | no |
| `outgoing` | money going out; some notes hold a real code and its exact amount | no |
| `repeated_name` | two people with one name and amount, one with a code and one without | only the row with the code |
| `truncated_note` | the bank cut the note inside the code | no |
| `cancelled` | valid code of a cancelled request | no |
| `shared_code` | two people used the same code | no |

The answers describe one pass over the whole statement, before anyone confirms anything. `expected` says whose money it
is, not that it should be accepted: a duplicate still names its request.

## Use from Python

```python
from bank_sim.generate import generate

scenario = generate(seed=1, transactions=10_000)
```

`scenario.answers[i]` belongs to `scenario.transactions[i]`. `Request.due` is what is still owed before the statement.

## Checks

```
python -m ruff check --config ../backend/pyproject.toml .
python -m ruff format --check --config ../backend/pyproject.toml .
MYPYPATH=../backend python -m mypy --strict --config-file ../backend/pyproject.toml bank_sim
```
