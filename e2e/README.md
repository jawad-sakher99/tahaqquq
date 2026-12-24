# End-to-end tests

Playwright walks through the app in a real browser. The tests start one server that holds the API, the worker and the
built web app, on port 28110 with a new database `tahaqquq_e2e`, and remove both at the end. The demo tests do the same on
port 28111 with `tahaqquq_e2e_demo`. All names and amounts are invented.

## Before the first run

1. PostgreSQL and Mailpit run: `docker compose up -d postgres mailpit` in the project folder.
2. The backend is installed: `uv sync` in `backend/`.
3. The web app is built: `npm ci && npm run build` in `frontend/`. Build it again after every change to it.
4. `npm ci` in this folder. The tests use the installed Chrome with an empty profile of its own.

## Commands

| Command                           | What it does                                        |
| --------------------------------- | --------------------------------------------------- |
| `npm test`                        | every test, one browser at a time, without a window |
| `npm test -- review`              | the files with "review" in their name               |
| `npm test -- -g "payer page"`     | the tests with these words in their name            |
| `npm test -- pages -g "ar, dark"` | all pages in one language and theme                 |
| `npm test -- --headed`            | with a window, to watch                             |

A failed test leaves a screenshot in `test-results/`, and the server writes `server-28110.log`.

## Settings

| Variable          | Default                                                                           |
| ----------------- | --------------------------------------------------------------------------------- |
| `E2E_PYTHON`      | Python of `backend/.venv`                                                         |
| `E2E_POSTGRES`    | `postgresql://tahaqquq:tahaqquq@127.0.0.1:25432`                                  |
| `E2E_MAILPIT`     | `http://127.0.0.1:28025`                                                          |
| `E2E_CHANNEL`     | `chrome`. With `chromium`, run `npx playwright install chromium` first            |
| `E2E_SCREENSHOTS` | not set. With `1`, `npm test -- screenshots` renews the pictures in `docs/images` |
