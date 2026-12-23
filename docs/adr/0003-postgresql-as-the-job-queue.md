# 0003: PostgreSQL is the job queue

Date: 2026-12-24. Status: accepted.

## Problem

Imports, matching and webhooks run outside the request. With a separate queue, a payment change and its job are saved in two places,
and a crash between them loses one or invents the other.

## Decision

Jobs are rows in PostgreSQL.

- **A job is written in the transaction of the change that needs it.** Both exist or neither does.
- **Workers lease jobs** with `FOR UPDATE SKIP LOCKED`, so any number of workers can run. A lease lasts 60 seconds and is extended while the job
  runs. When a worker dies, the lease ends and another worker takes the job.
- **The job's work and its completion are one transaction,** which commits only while the lease is still held. A worker that lost its
  lease changes nothing.
- **Failures are retried** with growing pauses, six attempts in all. Then the job is kept as dead, and an alert points to the runbook.
- **Every job is safe to run twice.** A webhook cannot be taken back, so each delivery carries an id by which the receiver can spot a repeat.
- **Live updates use `LISTEN` and `NOTIFY`** of the same database.

## Rejected

- **Redis with Celery or RQ:** one more service to run and back up, and the two-places problem comes back.
- **A message broker:** made for a volume this product does not have.

## Consequences

- A worker asks for work every second, so a job can wait that long.
- The queue shares the database's capacity. Webhook deliveries run after all other jobs, so a slow receiver does not delay matching.
- A connection pooler in transaction mode breaks `LISTEN`. The app needs a direct connection.
