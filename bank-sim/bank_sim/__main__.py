import argparse
import sys
from datetime import date
from pathlib import Path

import uvicorn

from bank_sim.benchmark import as_markdown, run
from bank_sim.files import answers_json, payers_csv, read_payers, statement_name
from bank_sim.generate import FIRST_DAY, generate
from bank_sim.layouts import LAYOUTS


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m bank_sim")
    commands = parser.add_subparsers(dest="command", required=True)
    statement = commands.add_parser("statement", help="write a statement and its answer key")
    statement.add_argument("--seed", type=int, default=1)
    statement.add_argument("--count", type=int, default=200, help="number of transactions")
    statement.add_argument("--layout", type=int, choices=LAYOUTS, default=1)
    statement.add_argument("--out", type=Path, required=True, help="folder to write to")
    statement.add_argument("--payers", type=Path, help="payers export of the app, to use its real codes")
    statement.add_argument(
        "--start", type=date.fromisoformat, default=FIRST_DAY, help="first day, YYYY-MM-DD"
    )
    serve = commands.add_parser("serve", help="offer the same files on a local page")
    serve.add_argument("--port", type=int, default=28100)
    benchmark = commands.add_parser("benchmark", help="compare the matching engine with the answer key")
    benchmark.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    benchmark.add_argument("--count", type=int, default=10_000, help="transactions for each seed")
    args = parser.parse_args()

    if args.command == "serve":
        uvicorn.run("bank_sim.server:app", host="127.0.0.1", port=args.port)
        return

    if args.command == "benchmark":
        report = run(args.seeds, args.count)
        sys.stdout.write(as_markdown(report))
        sys.exit(not report.passed)

    try:
        payers = read_payers(args.payers) if args.payers else []
        scenario = generate(args.seed, args.count, payers=payers, start=args.start)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    files = {
        statement_name(args.layout): LAYOUTS[args.layout].render(scenario.transactions),
        "answers.json": answers_json(scenario, args.layout),
    }
    if not payers:
        files["payers.csv"] = payers_csv(scenario)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (args.out / name).write_bytes(content)
        sys.stdout.write(f"{args.out / name}\n")


if __name__ == "__main__":
    main()
