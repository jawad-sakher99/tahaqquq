# Tahaqquq (تحقّق)

Confirms CliQ transfers by matching a bank statement against the payments an organiser expects.

**Status:** all features are built and tested, with synthetic data only. It has not read a real bank's file yet, so check the first import by hand.

## The problem

Student teams, events, courses and small sellers in Jordan collect fees by CliQ into an ordinary bank account. Payers send
screenshots, and the organiser compares names and amounts by hand. A screenshot does not prove that the money arrived, names are spelled
differently, some people pay the wrong amount, and one person sometimes pays for several.

## How it works

1. The organiser creates a collection with its prices and the CliQ alias to pay to.
2. Each payer gets a private page with the exact amount, the alias and a short code such as `TQ-CX5AZR` to write in the transfer note.
3. The organiser uploads the bank statement as CSV or Excel. Any bank works, and no bank sign-in is needed.
4. Tahaqquq confirms the certain payments. Everything else goes to a review queue, with the reasons for each suggestion.
5. The organiser confirms, splits or rejects. Reports go to Excel, and other systems are told by signed webhooks.

Four rules hold everywhere:

- When in doubt, a person decides. Only the exact code with the exact amount is confirmed automatically.
- Only money in the bank statement makes a payment paid. A claim or a screenshot never does.
- No money is counted twice.
- Tahaqquq never holds, moves or refunds money.

The app is in English and Arabic, with a full right-to-left layout.

## Screens

![Confirming one transfer that pays for two people, and the total going up](docs/images/review.gif)

| | |
|---|---|
| ![The overview says who still owes money and what needs attention](docs/images/overview.png) | ![A transfer next to the payment it may belong to, with the reasons](docs/images/review.png) |
| ![The reconciliation report explains every dinar of the statement](docs/images/reconciliation.png) | <img src="docs/images/payer-arabic-phone.png" alt="The payer's page on a phone, in Arabic" width="260"> |

All names and amounts are invented. There are more pictures in [docs/images](docs/images), also of the dark theme.

## Architecture

```mermaid
flowchart LR
  payer([Payer]) --> web
  organiser([Organiser]) --> web
  web["Web app<br>React"] -->|HTTP and WebSocket| api["API<br>FastAPI"]
  other["Another system"] -->|API key| api
  api --> db[("PostgreSQL<br>data and job queue")]
  worker["Worker<br>imports, matching, webhooks"] --> db
  worker -->|signed webhooks| other
```

The API and the worker are one codebase and one image. A job is saved in the same transaction as the change that needs it, so neither exists
without the other.

| Decision | Why | What it costs |
|---|---|---|
| [Fixed rules instead of machine learning](docs/adr/0001-explainable-matching-rules.md) | Every result has a reason that a treasurer can check | Some correct payments wait for a person |
| [Row locks and a database trigger around money](docs/adr/0002-money-guards.md) | Two people and a job can work at the same moment | A strict lock order that new code must follow |
| [PostgreSQL as the job queue](docs/adr/0003-postgresql-as-the-job-queue.md) | One service less, and no job without its change | Up to a second of waiting before a job starts |
| [An audit log in a hash chain](docs/adr/0004-audit-log.md) | Changes to the past show | Changes in one organisation wait for each other briefly |

Smaller choices are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Measured results

Measured on 2026-12-24 with invented data.

| What | Result |
|---|---|
| Wrong automatic confirmations | 0 in 150,000 synthetic transactions ([benchmark](docs/BENCHMARK.md)) |
| Certain payments confirmed without a person | 66,079 of 66,079 |
| Import of a statement with 10,000 rows | 5.7 s, and 7.5 s until its 1,000 payments are confirmed |
| The payer's page at 50 requests a second | 95% answered within 24 ms, no errors in 2,001 requests |
| Upgrade on Kubernetes at 30 requests a second | 3,001 of 3,001 answered |
| A broken release | Rolled back on its own, 1,333 of 1,333 requests answered meanwhile |
| Automated tests | 1,967 for the server, 256 for the web app and 50 in a real browser |

The speeds come from one laptop, with the load generator on the same machine. The k6 scripts are in [load](load).

## Run it locally

You need Git and Docker with Compose. From the project folder:

```sh
cp .env.example .env
docker compose up --build
```

| Address | What it is |
|---|---|
| http://localhost:25173 | Web app |
| http://localhost:28000/api/docs | API documentation |
| http://localhost:28025 | Mailpit, which catches every email the app sends |

1. Open the web app and sign up with any address, such as `you@example.com`.
2. Open the confirmation email in Mailpit.
3. Create an organisation and fill it with sample data.

Change a port in `.env` if another program uses it. The [bank simulator](bank-sim/README.md) makes larger synthetic statements with a known
right answer for every row.

## Limits

- It believes the uploaded file. A treasurer who uploads an invented statement can make payments look paid, and the audit log shows who did it.
- A transfer that is returned after its confirmation stays confirmed until a person undoes it. The overview warns when the returned row holds
  the payer's code.
- The same transfer in two files with different columns is stored twice. The preview and the review screen warn about it.
- Bank statements differ. The layouts tried so far are synthetic, not exports of real banks.
- The Kubernetes setup is for a local k3d cluster. It is not running anywhere in production.

The security limits are in [docs/SECURITY.md](docs/SECURITY.md).

## More

| Document | For |
|---|---|
| [Browser tests](e2e/README.md) | Walking through the whole app in a real browser, in both languages |
| [Integration](docs/INTEGRATION.md) | Creating payment requests from another system and receiving webhooks |
| [Security](docs/SECURITY.md) | Threat model, evidence and known limits |
| [Runbook](docs/RUNBOOK.md) | Alerts, backup, restore and the local cluster |
| [Live demo](docs/LIVE_DEMO.md) | Putting the public demo online |

## License

[MIT](LICENSE)
