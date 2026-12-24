# Security

Written 2026-12-24 from reading the code, then checked with tests. The requirements name the test that proves each point, or say
that there is none. Python paths start in `backend/app/`, tests in `backend/tests/unit/` and `backend/tests/integration/`.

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
| Hostile spreadsheet | Limits on size, rows (blank ones too), cells and unzipped bytes in `importing/files.py` |
| Formula in an export | `core/csv_export.py` `safe_cell`, text cells in `services/excel_export.py` |
| Personal data in logs | Ids only, no error messages, route templates in place of addresses |
| Changed audit log | A database trigger refuses changes, and a hash chain shows them |

## Requirements

These are the points of section 6 of the plan.

| Requirement | Evidence | Proven by |
|---|---|---|
| Argon2id passwords | `services/passwords.py` `hash_password`, `verify_password`. An unknown email costs the same work | `test_access_authentication.py`: `test_an_unknown_user_costs_the_same_hashing_as_a_wrong_password`, `test_sign_in_does_not_say_that_the_email_exists` |
| Short access token, rotating refresh token | `core/security.py` `create_access_token` (10 minutes), `services/auth.py` `refresh`, 30 days at most | `test_access_authentication.py`: `test_refreshing_replaces_the_token_and_keeps_the_end_of_the_session`, `test_only_an_unexpired_access_token_of_ours_signs_in`, `test_a_session_ends_after_its_time` |
| `HttpOnly`, `Secure`, `SameSite` cookies | `api/auth.py` `_set_cookie`. Only the CSRF cookie can be read by scripts. `COOKIE_SECURE` can turn `Secure` off | `test_access_authentication.py`: `test_the_cookies_are_set_safely`. No test for `COOKIE_SECURE=false` |
| Reusing an old refresh token revokes its family | `services/auth.py` `refresh`. Within 10 seconds it is treated as a second tab and gets an access token only | `test_access_authentication.py`: `test_an_old_refresh_token_ends_the_whole_session`, `test_a_second_tab_gets_an_access_token_but_no_refresh_token`, `test_tabs_that_refresh_at_once_make_one_new_token` |
| CSRF protection on every change | `api/deps.py` `check_csrf`, called by `get_current_user`. Sign-in routes accept JSON only. `api/live.py` checks the origin of WebSockets | `test_access_permissions.py`: `test_a_change_without_the_csrf_header_is_refused` on every changing tenant route, `test_live_updates_are_for_members_on_our_own_site_only`. `test_access_authentication.py`: `test_what_another_site_can_send_without_asking_is_refused` |
| Rate limits | `services/rate_limit.py` `hit`, used in `api/auth.py`, `api/imports.py`, `api/payment_requests.py`, `services/public_payments.py`, `services/api_keys.py`, `services/webhooks.py`, `services/invitations.py` | `test_access_authentication.py` (sign-in, emails, links, invented `X-Forwarded-For`), `test_access_organisations.py` (invitations), `test_api_keys_v1.py`, `test_imports_statements.py`, `test_payers_requests.py`, `test_webhooks_delivery.py`. Payer page: only its answer when limited |
| Page tokens of at least 128 bits, stored as a hash | `core/security.py` `new_token` (256 bits), `hash_token` | No test for the length, which is one line of code. `test_payers_page.py`: the stored hash does not open the page (`test_wrong_replaced_and_deleted_links_get_the_same_answer`) |
| `noindex`, `no-referrer` | `api/public_payments.py` `PrivatePageRoute`, `infra/docker/nginx/nginx.conf.template`, `core/static_site.py` | `test_payers_page.py`: `test_every_answer_stays_out_of_search_engines_caches_and_referrers`. `test_static_site.py`: `test_private_links_are_not_indexed_and_do_not_reach_the_metrics`. No automated test for nginx |
| Wrong and deleted page tokens get the same answer | `services/public_payments.py` `view_payment` | `test_payers_page.py`: `test_wrong_replaced_and_deleted_links_get_the_same_answer` |
| Another organisation's record is always 404 | `api/deps.py` `require`, `core/errors.py` `not_found` | `test_access_permissions.py` tries every tenant route with outsiders, foreign ids in the address, and foreign ids in bodies and queries. `test_every_route_of_the_app_is_known_here` fails when a route is added without a decision |
| Webhooks signed over time and body | `services/webhooks.py` `sign` (HMAC-SHA256). The receiver's side is in [INTEGRATION.md](INTEGRATION.md) | `test_webhooks_signature.py`: the receiver of the documentation accepts our signature and refuses changes. `test_webhooks_delivery.py`: `test_every_attempt_is_signed_with_the_time_it_is_sent` |
| Webhooks to public HTTPS only, checked on connect, no redirects | `services/safe_http.py` `parse_url`, `is_public`, `resolve`, `_CheckedBackend`, `post`. `WEBHOOK_ALLOW_PRIVATE` is refused in production | `test_webhooks_safe_http.py`: `test_a_name_that_became_internal_after_the_check_is_refused`, `test_the_socket_opens_to_the_address_that_was_checked`, `test_a_redirect_is_an_answer_and_is_not_followed`. `test_access_core.py`: `test_production_refuses_webhooks_to_private_addresses` |
| API keys shown once, hashed, limited by scope | `services/api_keys.py` `create`, `authenticate`, `api/v1.py` `require_scope` | `test_api_keys_v1.py`: `test_the_key_is_shown_once_and_only_its_hash_is_stored`, `test_each_scope_allows_only_its_own_call`, `test_a_revoked_key_stops_at_once_and_only_that_key` |
| `Idempotency-Key` for creating payment requests | `services/idempotency.py` `claim`, `services/integration.py` `create_payment_request` | `test_api_keys_v1.py`: `test_simultaneous_repeats_create_one_request`, `test_a_used_key_with_another_body_is_refused` |
| Exports neutralise formulas | `core/csv_export.py` `safe_cell`, `services/excel_export.py` `_Sheet`, `frontend/src/features/payers/csv.ts` | `test_money_reports.py` for Excel: `test_the_excel_files_hold_the_same_numbers`. No test for `csv.ts` |
| Security headers and CSP | `infra/docker/nginx/nginx.conf.template`, `core/static_site.py` `SecurityHeadersMiddleware`, `core/api_defaults.py` (no caching) | `test_static_site.py`: `test_every_answer_has_the_security_headers`. `test_access_errors.py`: `test_a_crash_has_the_security_headers_of_single_service_hosting`, `test_no_answer_may_be_cached`. No automated test for nginx |
| Containers without root, read-only filesystem | `compose.prod.yaml`, `infra/helm/tahaqquq/templates/_helpers.tpl` | No automated test. Development containers run as root. A host that runs `single.Dockerfile` decides about the filesystem |
| Export and delete personal data | `services/retention.py` `export_personal_data`, `delete_personal_data`, `empty_unneeded_texts` | `test_money_privacy.py`: `test_nothing_personal_is_left_in_any_table`, `test_a_confirmation_at_the_same_moment_leaves_no_name_behind`, `test_a_name_goes_when_the_last_collection_stops_needing_it` |
| The audit log keeps ids, not names | `services/audit.py` `record`. No caller passes a name, contact detail, note or address | `test_access_audit.py`: `test_a_change_and_its_event_are_one_transaction` looks at the event of every recorded tenant route, `test_changes_outside_the_organisations_address_are_recorded` |
| Each role does only what the plan allows | `core/permissions.py`, `api/deps.py` `require`. Services check again under a lock: `services/organisations.py` `hold_permission`, `lock_for` | `test_access_permissions.py`: `test_a_permitted_role_gets_through`, `test_everyone_else_is_refused_and_changes_nothing`. `test_access_organisations.py`: `test_a_change_that_waited_for_a_role_change_is_refused` |
| A changed audit log is noticed | `services/audit.py` `verify_chain` | `test_access_audit.py`: changed, deleted, swapped and moved rows. What it cannot see is under Known limits |
| No personal data in logs | `core/logging.py` `JsonFormatter`, `core/errors.py` `CrashMiddleware` | `test_access_errors.py`: `test_a_database_error_leaves_no_personal_data_in_the_log`, `test_no_route_writes_personal_data_or_a_secret_to_the_log` |
| Production refuses the example key | `core/config.py` `Settings` | `test_access_core.py`: `test_production_refuses_the_key_that_everybody_can_read` |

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
- Every member, also a viewer, sees the email addresses of the other members. Only payers' contacts are masked.
- Rate limits count fixed periods, so twice the limit can pass around the change of a period.
- `TRUSTED_PROXY_COUNT` must match the real number of proxies. Too low, and all visitors share one limit. Too high, and visitors can invent addresses.

**Privacy**

- Deleting personal data does not reach backups, money going out, or transfers that were never confirmed or suggested for the
  collection. Backups are not encrypted.
- A transfer that another collection needs keeps its sender and note. The daily clean-up empties them after that need ends.
- An invitation email shows the organisation's name, which its owner chooses freely.

**Operations**

- The app connects as the owner of its tables. Whoever takes over the app or the database can remove the triggers and write a new audit chain.
  The chain only proves something if its last hash is also kept elsewhere: events cut off the end leave a chain that looks whole.
- The database refuses to change or delete an audit event and to empty the table with `TRUNCATE`
  (`test_money_guards.py`: `test_the_audit_log_cannot_be_truncated`), as long as the triggers are there.
- Webhooks run after all other jobs, but organisations still wait for each other's slow receivers.
- Audit checks, exports and open WebSockets have no limit per user.
- Base images are chosen by tag, not by digest.

## Checks

| Check | Result |
|---|---|
| Review by reading | Done 2026-12-24 for `backend/app`, nginx, the Dockerfiles and Compose. Helm, Terraform and the backup scripts were read more quickly |
| ZAP baseline scan | 2026-12-24: 60 rules passed, 0 failed, 2 informational notes (below) |
| Trivy scan of the images | 2026-12-24: 0 high or critical findings that have a fix, and 0 secrets, in all four images |
| Python and npm dependency audit | 2026-12-24: 0 known vulnerabilities. CI repeats it |
| Secret scan of the whole history | 2026-12-24: 0 findings with gitleaks. CI repeats it |
| Tests for tenants, permissions and concurrency | Pass since 2026-12-24, also in CI: `test_access_*.py`, `test_money_*.py`, `test_jobs_queue.py` |

### ZAP baseline scan

2026-12-24, ZAP 2.17.1, against `compose.prod.yaml` on a local machine. ZAP opened 26 addresses without signing in, so it did not see the
pages behind the sign-in. It sends no attacks. Both notes need no change:

- **Suspicious comments:** the word "user" in a comment of the React library.
- **Modern web application:** the site is a single-page app.

In the same setup, checked by hand: all containers run without root, without capabilities and with a read-only file system. A WebSocket
without a session is closed with 4401, and one from another site is refused with 403. The metrics are not reachable from outside.
