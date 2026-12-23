"""Checks the audit log: `python -m app.audit_verify [--organisation ID]`. Exit code 1 when a chain is broken."""

import argparse
import sys
import uuid

from sqlalchemy import select, union

from app.core.db import get_sessionmaker
from app.models import AuditEvent, Organisation
from app.services.audit import verify_chain


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.audit_verify", description="Check the audit log.")
    parser.add_argument("--organisation", type=uuid.UUID, metavar="ID", help="check only this organisation")
    only: uuid.UUID | None = parser.parse_args().organisation

    broken = False
    with get_sessionmaker()() as session:
        # Both tables: a deleted organisation keeps its log, and a wiped log still has its organisation.
        everyone = union(select(Organisation.id), select(AuditEvent.organisation_id))
        for organisation_id in [only] if only else session.scalars(everyone).all():
            report = verify_chain(session, organisation_id)
            line = f"{organisation_id} checked={report.checked} last_hash={report.last_hash}"
            if report.intact:
                line += " ok"
            else:
                broken = True
                line += f" BROKEN reason={report.reason} position={report.broken_position or '-'}"
            sys.stdout.write(line + "\n")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
