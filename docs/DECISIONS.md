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
