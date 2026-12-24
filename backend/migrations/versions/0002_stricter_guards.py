"""Stricter guards: allocations only under READ COMMITTED, and no TRUNCATE of the audit log"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# Under REPEATABLE READ or SERIALIZABLE the sum would miss what others committed after this transaction began.
ISOLATION_CHECK = """
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'allocations need READ COMMITTED'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'allocation_isolation';
    END IF;"""


CHECK_ALLOCATION = """
CREATE OR REPLACE FUNCTION check_allocation() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    bank_row transactions%ROWTYPE;
    active numeric;
BEGIN
    SELECT * INTO bank_row FROM transactions WHERE id = NEW.transaction_id FOR UPDATE;
    IF bank_row.direction <> 'in' THEN
        RAISE EXCEPTION 'only incoming transactions can be allocated'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'allocation_direction';
    END IF;
    IF bank_row.organisation_id <> NEW.organisation_id OR NOT EXISTS (
        SELECT 1 FROM payment_requests WHERE id = NEW.request_id AND organisation_id = NEW.organisation_id
    ) THEN
        RAISE EXCEPTION 'allocation crosses organisations'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'allocation_organisation';
    END IF;
    SELECT coalesce(sum(amount), 0) INTO active
        FROM allocations WHERE transaction_id = NEW.transaction_id AND reversed_at IS NULL;
    IF active > bank_row.amount THEN
        RAISE EXCEPTION 'allocations exceed the transaction amount'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'allocation_total';
    END IF;
    RETURN NULL;
END $$;"""


def upgrade() -> None:
    op.execute(CHECK_ALLOCATION.replace("BEGIN", f"BEGIN{ISOLATION_CHECK}", 1))
    op.execute(
        "CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events"
        " FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_change()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_events_no_truncate ON audit_events")
    op.execute(CHECK_ALLOCATION)
