# Troubleshooting

## `make demo` fails validation

- Ensure `fixtures/demo-backend` is a git repo with a commit.
- Ensure pytest runs via `{python}` (resolved to the uv venv interpreter).
- Inspect `artifacts/<repair_id>/validation-*.json`.

## Docker errors in DRY_RUN/LIVE

Untrusted tests require Docker. If Docker Desktop is stopped, validation fails closed (no silent host fallback).

## Webhook 401

Verify `Sentry-Hook-Signature` against the raw body and `SENTRY_WEBHOOK_SECRET`.

## LIVE publish rejected

- `LIVE_EXECUTION_AUTHORIZED` must be `true`
- Branch protection must require PR reviews
- GitHub App must be installed on the target repo with Contents + Pull requests write

## SQLite vs Postgres

FIXTURE defaults to `sqlite+pysqlite:///.data/autofix.db`. Compose uses Postgres.
