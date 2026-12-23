# 0002: How money is protected from being counted twice

Date: 2026-12-24. Status: accepted, not yet proven under load.

## Problem

People confirm, split and undo while the matching job confirms on its own, all in the same second. A transfer must never
be given away beyond its amount, and an automatic confirmation must never rest on information that has just changed.

## Decision

**One lock order.** Everything that changes money takes its locks in this order and reads amounts only afterwards:

1. the organisation's matching lock (an advisory lock, only taken by the matching job)
2. transactions, by id (`FOR UPDATE`)
3. payment requests, by id (`FOR NO KEY UPDATE`, so that inserting a row that refers to a request never waits)
4. the organisation's audit chain

Queueing a matching run comes before step 4. It locks a waiting job with `SKIP LOCKED`, so it never waits.

**The matching job works on a snapshot.** The engine runs without row locks. Then the affected rows are locked and read
again. A transaction or request that differs from the snapshot is left alone, and another run is queued.

**Only certain matches are automatic.** On top of the engine's rule M1, a person decides when:

- the transaction was ever allocated before (split or undone)
- a refund was recorded for the request
- the request already got a transfer of exactly this amount. The same bank row imported from another file layout has
  another fingerprint, so it could otherwise pay the second instalment. Two equal instalments therefore need one click
- an outgoing row names the request's code, so the money may have been sent back

**The database has the last word.** The trigger `check_allocation` repeats the checks on amount, direction and
organisation. The service checks first, to give a clear error, and translates the trigger's error if it still fires.

**One way out.** Every change to a paid amount ends in `save_payment_changes`: write, queue matching, write the audit events.

**Undo and refunds.** A confirmation cannot be undone if the request's refunds would then exceed what was paid. The refund
says that this money arrived and went back, so both records cannot be true at once. A refund record cannot be removed.

## Rejected

- **`SERIALIZABLE` transactions:** every caller would need a retry loop, and a whole matching run would often be repeated.
- **Only the trigger:** it protects the transaction's amount, but not a request from being paid twice automatically.
- **The matching lock for people too:** simpler, but a confirmation would wait for a whole matching run.

## Consequences

- New code that locks more than one of these must follow the order above.
- People wait for the matching job only while it saves. One run saves at most 1,000 confirmations to keep that short.
- A person may overpay a request on purpose, so two people confirming two transfers for one request both succeed. The
  request then shows as overpaid, and either confirmation can be undone.
