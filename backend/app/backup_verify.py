"""Writes a backup together with what it holds, and checks a restored database against that.

`python -m app.backup_verify dump FOLDER` writes FOLDER/tahaqquq.dump and FOLDER/manifest.json.
`python -m app.backup_verify check FOLDER/manifest.json` exits with 1 when the database differs from the manifest.
The connection comes from PGHOST, PGUSER, PGPASSWORD and the other libpq variables, the same as for pg_dump.
"""

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, MetaData, Numeric, create_engine, func, select, union
from sqlalchemy.orm import Session

from app.models import Allocation, AuditEvent, Organisation
from app.services.audit import verify_chain


def contents(connection: Connection) -> dict[str, Any]:
    """Row counts, money totals and the end of every audit chain. It holds ids and numbers, no personal data."""
    # Read from the database and not from the models, so a backup of an older version can be checked too.
    found = MetaData()
    found.reflect(connection)
    tables: dict[str, Any] = {}
    for table in found.sorted_tables:
        money = [column for column in table.columns if isinstance(column.type, Numeric)]
        sums = [func.coalesce(func.sum(column), 0) for column in money]
        rows, *totals = connection.execute(select(func.count(), *sums).select_from(table)).one()
        tables[table.name] = {
            "rows": rows,
            "totals": {column.name: str(total) for column, total in zip(money, totals, strict=True)},
        }

    active = select(func.coalesce(func.sum(Allocation.amount), 0)).where(Allocation.reversed_at.is_(None))
    # Both tables: a deleted organisation keeps its log, and a wiped log still has its organisation.
    everyone = union(select(Organisation.id), select(AuditEvent.organisation_id))
    with Session(connection) as session:
        organisations = session.scalars(everyone).all()
        chains = {str(id_): asdict(verify_chain(session, id_)) for id_ in organisations}
        return {"tables": tables, "active_allocations": str(session.scalar(active)), "audit_chains": chains}


def broken_chains(found: dict[str, Any]) -> list[str]:
    return [
        f"audit chain of organisation {id_} is broken: {chain['reason']}"
        for id_, chain in found["audit_chains"].items()
        if chain["reason"]
    ]


def differences(expected: Any, actual: Any, path: str = "") -> list[str]:
    if isinstance(expected, dict) and isinstance(actual, dict):
        return [
            line
            for key in sorted(expected.keys() | actual.keys())
            for line in differences(expected.get(key), actual.get(key), f"{path}/{key}")
        ]
    return [] if expected == actual else [f"{path}: backup has {expected}, this database has {actual}"]


def dump(connection: Connection, folder: Path) -> list[str]:
    # pg_dump reads the same snapshot as the totals, so payments made meanwhile are in neither.
    # The snapshot lives as long as this transaction, so the connection stays open until pg_dump is done.
    snapshot = connection.scalar(select(func.pg_export_snapshot()))
    found = contents(connection)
    manifest = {"created_at": datetime.now(UTC).isoformat(), "contents": found}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    subprocess.run(  # noqa: S603  (fixed arguments, no shell)
        [  # noqa: S607  (the image puts pg_dump on the path)
            "pg_dump",
            "--format=custom",
            "--no-password",
            f"--snapshot={snapshot}",
            f"--file={folder / 'tahaqquq.dump'}",
        ],
        check=True,
    )
    return broken_chains(found)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.backup_verify", description="Write or check a backup."
    )
    parser.add_argument("action", choices=["dump", "check"])
    parser.add_argument("path", type=Path, help="dump: an existing folder. check: the manifest.")
    args = parser.parse_args()

    engine = create_engine("postgresql+psycopg://", isolation_level="REPEATABLE READ")
    with engine.connect().execution_options(postgresql_readonly=True) as connection:
        if args.action == "dump":
            for warning in dump(connection, args.path):
                sys.stderr.write(f"WARNING {warning}\n")
            # A damaged log is a reason to look, not a reason to have no backup.
            return 0
        manifest = json.loads(args.path.read_text(encoding="utf-8"))
        found = contents(connection)

    problems = differences(manifest["contents"], found) + broken_chains(found)
    for problem in problems:
        sys.stderr.write(f"PROBLEM {problem}\n")
    if not problems:
        rows = sum(table["rows"] for table in found["tables"].values())
        sys.stdout.write(f"OK {rows} rows, all totals and {len(found['audit_chains'])} audit chains match\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
