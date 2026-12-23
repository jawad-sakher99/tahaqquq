# Runbook

What to do when something breaks. Each Prometheus alert links to the section with its name.

## Where to look

Start the app with monitoring (set `GRAFANA_PASSWORD` in `.env` first):

```bash
docker compose -f compose.yaml -f compose.observability.yaml up -d
```

| What | Where |
|---|---|
| Dashboards | Grafana, http://localhost:23000, user `admin`, password from `.env` |
| Alerts and raw queries | Prometheus, http://localhost:29090/alerts |
| Logs | `docker compose logs --since 15m api worker` |
| Database | `docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'` |

Every answer from the API has an `x-request-id` header. Search the logs for it to find one request.

Three things are always safe:

- **Restarting the API or the worker.** Jobs live in PostgreSQL. A job that was cut off is picked up again when its lease ends.
- **Running a job twice.** Every job is written to allow it.
- **Waiting.** While Tahaqquq is down no money moves and none is lost. Confirmations are only late.

Never change payments, allocations or audit events by hand in the database.

## Backup and restore

Start daily backups: `docker compose -f compose.yaml -f compose.backup.yaml up -d --build`.
In production use `-p tahaqquq-prod -f compose.prod.yaml -f compose.backup.yaml`, and the same options below.

Back up now:

```bash
docker compose -f compose.yaml -f compose.backup.yaml exec backup backup.sh
```

Restore the newest backup into a new, empty database and compare it:

```bash
docker compose -f compose.yaml -f compose.backup.yaml exec backup createdb tahaqquq_restore
docker compose -f compose.yaml -f compose.backup.yaml exec backup restore-check.sh latest tahaqquq_restore
```

It ends with `OK` when all rows, totals and audit chains match. The live database is never a valid target.
To go live with the restored copy, stop the API and the worker, set `POSTGRES_DB=tahaqquq_restore` in `.env`, and start everything again.

Backups hold names and phone numbers, are not encrypted, and sit on the same computer as the database. Keep an encrypted copy elsewhere.

In Git Bash on Windows, put `MSYS_NO_PATHCONV=1` in front of a command that contains a container path.

## ApiDown

**Meaning.** Prometheus has not reached any API process for 1 minute. Organisers and payers see an error page.

**Check**
1. `docker compose ps api`: is it running, restarting or unhealthy?
2. `docker compose logs --tail 100 api`: the last error before it stopped.
3. If the site still answers, only the metrics port is missing. Check that `METRICS_PORT` is set for the API.

**Do**
- Stopped or stuck: `docker compose restart api`.
- It exits on start with a settings error: fix the named variable in `.env`, then `docker compose up -d api`.
- It broke with the last release: go back to the previous image.

## WorkerDown

**Meaning.** Prometheus has not reached any worker for 1 minute. The site opens, but imports, matching and webhooks do not run.
This fires even when no job is waiting. [QueueStalled](#queuestalled) follows as soon as one waits for 2 minutes.

**Check**
1. `docker compose ps worker`
2. `docker compose logs --tail 100 worker`

**Do**
- `docker compose up -d worker`. Waiting jobs start on their own.
- It stops again on the same job: find that job as in [DeadJobs](#deadjobs) and fix its cause first.

## DatabaseUnreachable

**Meaning.** The processes run, but could not read the job queue within 2 seconds for 1 minute. Queue alerts are blind until this is fixed.

**Check**
1. `docker compose ps postgres` and `docker compose logs --tail 50 postgres`
2. `curl http://localhost:28000/api/health/ready`: a 503 means the API cannot use the database either.
3. If the API is ready, the database is slow. Look for long queries:

   ```sql
   SELECT pid, now() - query_start AS running, state, wait_event_type, left(query, 80)
   FROM pg_stat_activity WHERE state <> 'idle' ORDER BY query_start;
   ```

**Do**
- Stopped: `docker compose up -d postgres`. The API and worker reconnect on their own.
- Disk full: free space first, then start it. Never delete files inside the data volume.
- Too many connections: restart the API and the worker.

## QueueStalled

**Meaning.** A job that should have started has waited more than 2 minutes. New statements stay "in progress" and payments are confirmed late.
Nothing is lost.

**Check**
1. Is [WorkerDown](#workerdown) firing too? Start there.
2. Dashboard "Queue and matching": is the queue growing, or is one long job in front?
3. See what waits:

   ```sql
   SELECT type, status, count(*), min(run_after) AS oldest, max(attempts) AS attempts
   FROM jobs WHERE status IN ('queued', 'running') GROUP BY type, status ORDER BY oldest;
   ```

**Do**
- The worker is stopped: `docker compose up -d worker`.
- The worker runs but its log is silent: `docker compose restart worker`. The job it held returns when its lease ends.
- It works but cannot keep up: add a second one with `docker compose up -d --scale worker=2`. Workers never take the same job.

The alert ends when the oldest job is picked up.

## DeadJobs

**Meaning.** A job failed every retry and was parked. Its import, matching run or webhook did not happen. It stays parked until someone acts.

**Check**

```sh
docker compose exec worker python -m app.jobs.admin list-dead
```

Search the worker log for the job id to see the full error.

**Do**
1. Fix the cause first. The same input fails the same way again.
2. Put the job back:

   ```sh
   docker compose exec worker python -m app.jobs.admin retry <job id>
   ```

3. Check that it finished: its status becomes `done`.

## ApiErrors

**Meaning.** More than 5% of requests ended in a server error for 5 minutes. Health checks are not counted.

**Check**
1. Dashboard "Overview", panel "Server errors by route": one route or all of them?
2. `docker compose logs --since 15m api`: look for lines with `"level": "ERROR"`.
3. All routes at once usually means the database. See [DatabaseUnreachable](#databaseunreachable).

**Do**
- It started with a release: go back to the previous image, then investigate.
- One route: open an issue with the request id and the error. Leave names, phones and notes out of it.

## ApiSlow

**Meaning.** For 10 minutes, more than 5% of requests took longer than 1 second.

**Check**
1. Dashboard "Overview", panel "Slowest routes".
2. Long queries or waiting locks, with the query in [DatabaseUnreachable](#databaseunreachable).
3. `docker stats --no-stream`: is a container at its memory or CPU limit?

**Do**
- One heavy query: let it finish, or stop it with `SELECT pg_cancel_backend(<pid>);`.
- A large import runs at the same time: wait for it to end.
- It stays slow with normal traffic: look at the plan of the slow query with `EXPLAIN (ANALYZE, BUFFERS)`.

## WebhooksFailing

**Meaning.** More than half of the webhook attempts in the last 15 minutes failed. Payments in Tahaqquq are correct, but connected systems
do not hear about them.

**Check**

```sql
SELECT endpoint_id, response_code, last_error, count(*)
FROM webhook_deliveries
WHERE status <> 'delivered' AND created_at > now() - interval '1 hour'
GROUP BY endpoint_id, response_code, last_error ORDER BY count(*) DESC;
```

**Do**
- One endpoint: the problem is on the receiving side. Tell its owner. Retries continue by themselves.
- Every endpoint: check that the worker can reach the internet and resolve names.
- Never turn off the address checks to make a delivery pass. They stop requests into the private network.

## On the k3d cluster

Name the cluster every time: `kubectl --context k3d-tahaqquq -n tahaqquq ...`

- **Logs:** `logs deployment/tahaqquq-api` (or `-worker`, `-web`). A failed migration: `logs job/tahaqquq-migrate`.
- **Go back a release:** `helm --kube-context k3d-tahaqquq -n tahaqquq rollback tahaqquq`. The database is not rolled back, so each migration must
  keep the previous version working.
- **After changing a Secret:** `rollout restart deployment`.
- **Sign-in to the tools is broken:** `kubectl --context k3d-tahaqquq -n tahaqquq-ops port-forward service/grafana 23000:80`, user `admin`,
  password from `terraform output -raw grafana_admin_password`.
