# Decisions

Small choices, newest at the bottom. Large ones have their own file in `adr/`.

| Date | Decision | Why | Rejected |
|---|---|---|---|
| 2026-12-24 | Synchronous SQLAlchemy with psycopg 3 | Row locks and transactions are easier to read and to test without async, and FastAPI runs these routes in threads | Async sessions with asyncpg |
| 2026-12-24 | `uv` for Python packages | One lock file, the same versions on Windows, in Docker and in CI | pip-tools, Poetry |
| 2026-12-24 | TypeScript 6 | typescript-eslint does not support TypeScript 7 yet | TypeScript 7 without type-aware lint rules |
| 2026-12-24 | i18next | Arabic has six plural forms, and i18next handles them through `Intl.PluralRules` | A hand-written translation helper |
| 2026-12-24 | The font (Alexandria) is served by the app | One family covers Arabic and Latin, and no visitor data goes to a font service | Google Fonts |
| 2026-12-24 | English is the default language, Arabic is complete | Set by the owner. The payer page follows the browser language, because a payer never sees a settings screen | Arabic as the default |
| 2026-12-24 | Digits are 0-9 on Arabic screens too | They match the bank statement and the reference codes | Arabic-Indic digits |
| 2026-12-24 | Confirming an email needs the password chosen at sign-up | Otherwise a stranger could sign up with someone's address, and that person's click would activate the stranger's password | A link alone |
| 2026-12-24 | Strict sign-in limits count per email and address together | A limit per email alone lets anyone lock the owner out | A limit per email only |
| 2026-12-24 | Role changes and invitations re-read the actor's role under the organisation lock | The role checked by the route can change while the request waits | Only the check in the route |
| 2026-12-24 | A payer CSV is imported completely or not at all, and `12,500` is refused | Half an import is hard to repair, and the comma can mean two amounts | Skipping bad lines, guessing |
| 2026-12-24 | A bank row is identified by reference, day, amount and direction, plus its count in the file | Some banks give one reference to a transfer and its fee | The reference alone |
| 2026-12-24 | Identical rows inside one file are all imported | Dropping one could lose real money. Two transfers with one code go to a person | Removing repeats |
| 2026-12-24 | In the review queue one key confirms only exact matches and complete splits | A single key must never accept a guess | Preselecting the best suggestion |
| 2026-12-24 | Each part of the reconciliation is summed on its own | Calculating one part as the rest would hide errors | A remainder |
| 2026-12-24 | A repeated API call with the same `Idempotency-Key` returns no private link | The link would have to be stored, and deleting personal data would miss it | Storing it encrypted |
| 2026-12-24 | Webhooks retry 7 times in about 25 hours, to public HTTPS addresses only | A day covers most outages, and an open target could reach our own network | Any address |
| 2026-12-24 | A separate backup image with `pg_dump` and the app | The restore check needs both the server's tools and the app's audit check | A second audit check in SQL |
| 2026-12-24 | A broken audit chain warns but does not stop a backup | A damaged log is a reason to keep more copies, not fewer | Stopping |
| 2026-12-24 | One sign-in in front of all internal tools (Traefik, oauth2-proxy, Dex) | One place to allow a group. Dex is small and supports groups for its local users | A proxy per tool, Keycloak |
| 2026-12-24 | PostgreSQL and Mailpit are a separate Helm chart | The migration job needs the database before the app is installed, and real hosting brings its own database | One chart for everything |
| 2026-12-24 | A cluster image tag is never reused for another build | Terraform and Kubernetes see no change when only the image behind a tag changes | `latest` |
| 2026-12-24 | The public demo refuses every change that is not on a list | A new feature stays closed until someone decides, and strangers share one account | A check in each route |
| 2026-12-24 | The demo imports only its own sample statements, compared byte for byte | A visitor could otherwise upload a real bank statement | Accepting any file |
| 2026-12-24 | A repeated amount, or a code that also appears on money going out, goes to a person | One bank row imported with other columns could confirm a second instalment. The cost is one click for the second of two equal instalments | Relying on the preview warning |
| 2026-12-24 | One comma without a decimal point (`12,500`) is a bad row in a statement too. `1,234,567`, `1,234.500` and the Arabic thousands mark are read | JOD has 3 decimals, so it can mean 12.5 or 12,500 dinars. A bank that writes `1,250` for whole dinars gets bad rows | Reading it as thousands, guessing from the other rows |
| 2026-12-24 | In a statement with one amount column, a positive amount in a row marked as debit (DR, D, Debit, مدين, سحب) is a bad row, and no columns are suggested for such a file | The money went out, and read as money in it could confirm a payment | Turning the sign around, a third way to read amounts |
| 2026-12-24 | Error logs hold the type and the place of an error, never its message | A PostgreSQL message quotes the values, which can be names and phones | Hiding only the SQL parameters |
| 2026-12-24 | One guard around every change in the web app, kept closed for 350 ms after a success | A fast second click was sent before the button looked busy, and the second click of a pair landed on the opposite button | A fix in each button, an idempotency key on every route |
| 2026-12-24 | The form of a refund makes the id of its refund | A double tap, a lost answer or a second try records one refund | Only blocking the button |
| 2026-12-24 | The web app works without browser storage, but then forgets the language and the theme | A payer with blocked storage must still see the page with the code | Asking the payer to change a setting |
| 2026-12-24 | After a person rejected or dismissed a transfer, a new one of the same amount for that payment goes to a person | It can be the same bank row with other columns. The cost is one click when the payer really pays again | Comparing the texts of both rows |
| 2026-12-24 | A collection with deleted personal data takes no new transfer, and a refund only without a note | Both would bring a name back. The refund itself must stay possible, because it is about money | Emptying the texts of the new transfer, dropping the note silently |
| 2026-12-24 | Deleting personal data also empties transfers that were undone or only suggested, except pairs a person rejected and money that another request has now | Their note or sender points to these payers. A rejected or reassigned transfer belongs to someone else | Confirmed transfers only |
| 2026-12-24 | A name that another collection still needs is emptied by the daily clean-up, at most about a day after that need ends while a worker runs | The clean-up needs only the transaction locks. At the end of a matching run they would come after the audit chain, against ADR 0002 | A sweep in every matching run |
| 2026-12-24 | The refund form makes the id of the refund record | A second click or a repeated request finds the first record | An idempotency table for the web app |
| 2026-12-24 | The dashboard compares returned money with refunds by day and by code | Many statements have no time. A warning too many costs a look, a missing one costs money | Undoing the confirmation automatically |
| 2026-12-24 | The daily clean-up deletes webhook deliveries after 90 days and idempotency keys after 30 days. A delivery that was just sent again stays | Both tables grew for ever. A caller repeats a call within minutes, not weeks | Keeping them for ever, a setting for each |
| 2026-12-24 | Amounts in requests are strings only. Whole JSON numbers are refused too | One rule for callers: 15 would work and 15.5 would not | Accepting whole numbers |
| 2026-12-24 | Engine version 2: a name whose spelling is unclear keeps both readings | العمري and "Al-Omari" were read as different people. A name is only ever a hint for review | A list of exceptions for names such as Elias and Alawneh |
| 2026-12-24 | The simulator uses only payers with the status `unpaid` from an app export | Its answer key needs the whole amount to be due | Reading what is still owed from partly paid rows |
| 2026-12-24 | A price option that is not in the collection answers 404 with its own code `price_option_unknown` | Another organisation's record is always 404, and the web app can still say what to do | 422, or the general `not_found` |
| 2026-12-24 | Unexpected errors are answered inside all other middleware | The 500 then has the request id, the security headers and `no-store`, and its log line has the same id | Only the framework's handler, which runs outside |
| 2026-12-24 | A body that cannot be read at all answers 400 `invalid_input` | The web app has a sentence for it | A new code |
| 2026-12-24 | Installed on the development machine with `winget`: Helm 4.3.3, Terraform 1.17.3, k3d 5.9.0. k6 2.4.0 comes from its official release, with the checksum compared, and stays in a local folder | The cluster, Terraform and load checks need them | Running them only in CI |
| 2026-12-24 | The web image starts from the official `nginx:1.30-alpine`, upgrades its packages and runs as user 101 | `nginx-unprivileged` had 39 fixable high or critical findings and no newer build. After the change: 0 | Waiting for a new build, ignoring the findings |
| 2026-12-24 | The browser tests run in CI with the Chrome of the runner | They were the only tests that CI did not run | Only by hand before a release |
