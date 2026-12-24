# Security

Written 2026-12-24 from reading the code. **Nothing here is tested yet.** "Built, not tested" means that the code is there and
that no test proves it. Python paths start in `backend/app/`.

## Threat model

### What we protect

1. **The truth about payments.** Nobody is shown as paid without money in the bank statement, and no money counts twice.
2. **Personal data.** Names, phones and emails of payers, and names and notes in bank rows.
3. **Access.** Passwords, sessions, private payment links, API keys, webhook secrets, `SECRET_KEY`.
4. **The audit log.** Who changed what.

Tahaqquq holds no money and no bank sign-in, so there is none to steal.

### Who can cause harm

| Actor | What they can reach |
|---|---|
| Stranger | Sign-up, sign-in, the public payment page |
| Payer | Their own page. They also choose the note of their transfer, which we read |
| Member with a low role, or a removed member | Their own organisation, and links or keys they kept |
| Another organisation | Its own data, in the same database |
| Owner of a webhook address | The answers to our requests |
| Whoever made an uploaded file | Our file parser |

### Trust boundaries

- **Browser to API.** Every request is checked again. The web app only hides buttons.
- **Uploaded files and bank notes to our code.** Hostile input.
- **Worker to webhook addresses.** We connect to an address that a customer chose.
- **Organisation to organisation.** Separated by a filter in every query, not by the database.
- **API and worker to PostgreSQL.** Trusted. Whoever controls the database controls everything.

### Main threats

| Threat | What stops it |
|---|---|
| Wrong automatic confirmation | Only rule M1 confirms: `matching/engine.py` `_by_code`, `_is_exact`. `services/matching.py` `_is_certain` checks again and sends split, undone, refunded, repeated, returned or turned down money to a person |
| A decision on old data | `services/matching.py` `match_transactions` locks the rows, reads them again and leaves alone what changed |
| Money counted twice | Row locks in `services/allocations.py`, then the database trigger `check_allocation`. One lock order, see [ADR 0002](adr/0002-money-guards.md) |
| A bank row imported twice | Fingerprints in `importing/statement.py`, a unique constraint, and the warning `may_repeat` for other columns |
| A claim or screenshot shown as payment | `services/status.py` `payment_status` uses allocations and refunds only. `services/public_payments.py` `claim_payment` stores a time and nothing else |
| Reading another organisation | `api/deps.py` `require` answers 404 to outsiders. Every service query filters by organisation |
| Using a role after losing it | The role is read on every request, and again under a lock in `services/organisations.py` `hold_permission` and `lock_for` |
| Stolen session | Short access token, rotating refresh token, sessions that can be revoked at once |
| Guessing passwords, links or keys | Rate limits, 256 random bits in links and keys |
| Webhooks into our network (SSRF) | `services/safe_http.py` checks the address that it really connects to |
| Hostile spreadsheet | Limits on size, cells and unzipped bytes in `importing/files.py` |
| Formula in an export | `core/csv_export.py` `safe_cell`, text cells in `services/excel_export.py` |
| Personal data in logs | Ids only, no error messages, route templates in place of addresses |
| Changed audit log | A database trigger refuses changes, and a hash chain shows them |

## Requirements

These are the points of section 6 of the plan.

| Requirement | Evidence | Status |
|---|---|---|
| Argon2id passwords | `services/passwords.py` `hash_password`, `verify_password`. An unknown email costs the same work | Built, not tested |
| Short access token, rotating refresh token | `core/security.py` `create_access_token` (10 minutes), `services/auth.py` `refresh`, 30 days at most | Built, not tested |
| `HttpOnly`, `Secure`, `SameSite` cookies | `api/auth.py` `_set_cookie`. Only the CSRF cookie can be read by scripts. `COOKIE_SECURE` can turn `Secure` off | Built, not tested |
| Reusing an old refresh token revokes its family | `services/auth.py` `refresh`. Within 10 seconds it is treated as a second tab and gets an access token only | Built, not tested |
| CSRF protection on every change | `api/deps.py` `check_csrf`, called by `get_current_user`. Sign-in routes accept JSON only. `api/live.py` checks the origin of WebSockets | Built, not tested |
| Rate limits | `services/rate_limit.py` `hit`, used in `api/auth.py`, `api/imports.py`, `api/payment_requests.py`, `services/public_payments.py`, `services/api_keys.py`, `services/webhooks.py`, `services/invitations.py` | Built, not tested |
| Page tokens of at least 128 bits, stored as a hash | `core/security.py` `new_token` (256 bits), `hash_token` | Built, not tested |
| `noindex`, `no-referrer` | `api/public_payments.py` `PrivatePageRoute`, `infra/docker/nginx/nginx.conf.template`, `core/static_site.py` | Built, not tested |
| Wrong and deleted page tokens get the same answer | `services/public_payments.py` `view_payment` | Built, not tested |
| Another organisation's record is always 404 | `api/deps.py` `require`, `core/errors.py` `not_found` | Built, not tested. **The automated test of every tenant endpoint does not exist yet** |
| Webhooks signed over time and body | `services/webhooks.py` `sign` (HMAC-SHA256). The receiver's side is in [INTEGRATION.md](INTEGRATION.md) | Built, not tested |
| Webhooks to public HTTPS only, checked on connect, no redirects | `services/safe_http.py` `parse_url`, `is_public`, `resolve`, `_CheckedBackend`, `post`. `WEBHOOK_ALLOW_PRIVATE` is refused in production | Built, not tested |
| API keys shown once, hashed, limited by scope | `services/api_keys.py` `create`, `authenticate`, `api/v1.py` `require_scope` | Built, not tested |
| `Idempotency-Key` for creating payment requests | `services/idempotency.py` `claim`, `services/integration.py` `create_payment_request` | Built, not tested |
| Exports neutralise formulas | `core/csv_export.py` `safe_cell`, `services/excel_export.py` `_Sheet`, `frontend/src/features/payers/csv.ts` | Built, not tested |
| Security headers and CSP | `infra/docker/nginx/nginx.conf.template`, `core/static_site.py` `SecurityHeadersMiddleware`, `core/api_defaults.py` (no caching) | Built, not tested |
| Containers without root, read-only filesystem | `compose.prod.yaml`, `infra/helm/tahaqquq/templates/_helpers.tpl` | Built, not tested. Development containers run as root. A host that runs `single.Dockerfile` decides about the filesystem |
| Export and delete personal data | `services/retention.py` `export_personal_data`, `delete_personal_data`, `empty_unneeded_texts` | Tested: `test_money_privacy.py` |
| The audit log keeps ids, not names | `services/audit.py` `record`. No caller passes a name, contact detail, note or address | Built, not tested |

## Known limits

**Money**

- **We believe the uploaded file.** A treasurer can upload an invented statement or choose the wrong columns. The audit log shows who did it.
- **A transfer that is returned later stays confirmed.** The dashboard lists the payment if the outgoing row names its code. A person
  has to undo it or record a refund. A return without the code is not noticed.
- **The same bank row from another file layout is stored as a second transfer.** The preview and the review queue warn. It cannot pay on
  its own a request that already got a transfer of the same amount, but a person can confirm it.
- **A refund record cannot be removed.** The form gives each refund an id, so two clicks record one refund.

**Access**

- An API key keeps working after the owner who made it is removed. Revoke the keys that this person knew.
- The CSRF token is not tied to the session. Someone who controls another subdomain of the same site could set the cookie.
- Failed sign-ins are limited but not written to the audit log.
- Rate limits count fixed periods, so twice the limit can pass around the change of a period.
- `TRUSTED_PROXY_COUNT` must match the real number of proxies. Too low, and all visitors share one limit. Too high, and visitors can invent addresses.

**Privacy**

- Deleting personal data does not reach backups, money going out, or transfers that were never confirmed or suggested for the
  collection. Backups are not encrypted.
- A transfer that another collection needs keeps its sender and note. The daily clean-up empties them after that need ends.
- An invitation email shows the organisation's name, which its owner chooses freely.

**Operations**

- The app connects as the owner of its tables. Whoever takes over the app or the database can remove the triggers and write a new audit chain.
  The chain only proves something if its last hash is also kept elsewhere.
- Webhooks run after all other jobs, but organisations still wait for each other's slow receivers.
- Audit checks, exports and open WebSockets have no limit per user.
- Base images are chosen by tag, not by digest.

## Checks

| Check | Result |
|---|---|
| Review by reading | Done 2026-12-24 for `backend/app`, nginx, the Dockerfiles and Compose. Helm, Terraform and the backup scripts were read more quickly |
| ZAP baseline scan | **Not run yet** |
| Trivy scan of the images | **Not run yet** |
| Python and npm dependency audit | **Not run yet** |
| Tests for concurrency | `backend/tests/integration/test_money_*.py` |
| Tests for tenants and permissions | On another branch, not merged here |

### ZAP baseline scan

**Not run yet.** It belongs to the test stage and runs against the local production Compose file only. Write here: the date, the
version, the address, every warning, and what was done about it.
