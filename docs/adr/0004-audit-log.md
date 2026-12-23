# 0004: The audit log is a chain that holds no names

Date: 2026-12-24. Status: accepted.

## Problem

Members share the power to say who has paid. When two of them disagree, the history must be complete and hard to change. At the same time
payers can ask for their personal data to be deleted, and a log that cannot change cannot forget.

## Decision

- **Every change writes its event in the same transaction.** No change without an event, no event without a change.
- **Each event's hash covers its content and the previous hash** of its organisation. Changing, removing or reordering an
  old event breaks every hash after it. Owners can check the chain in the app, and a restored backup is checked too.
- **A database trigger refuses updates and deletes.**
- **Events hold ids, amounts and states, never names, phones or notes.** Deleting personal data leaves the log untouched and still valid.

## Rejected

- **Logging whole rows:** simpler, but the log would keep the data that must be deletable.
- **One chain for all organisations:** every change in the system would wait for one lock.

## Consequences

- Changes inside one organisation wait for each other for a moment, because each needs the previous hash. The event is written last to keep it short.
- The chain shows tampering but does not prevent it. Whoever controls the database can build a new chain. Only a hash kept elsewhere proves more.
