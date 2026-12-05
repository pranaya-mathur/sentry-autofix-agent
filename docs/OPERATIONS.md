# Operations

## Processes

- API: `uvicorn app.main:app --port 8000`
- Worker: `python -m app.worker`
- Compose: `make up` / `make down`

## Useful CLI

```bash
uv run sentry-autofix doctor
uv run sentry-autofix config-validate
uv run sentry-autofix demo
uv run sentry-autofix repair-run --issue ID --mode FIXTURE
uv run sentry-autofix repair-status <repair_id>
uv run sentry-autofix patch-show <repair_id>
uv run sentry-autofix validate-show <repair_id>
```

## Retention

Artifacts under `ARTIFACT_ROOT` (default `./artifacts`). Configure `ARTIFACT_RETENTION_DAYS`.

## Metrics / logs

Structured JSON logs via structlog with repair IDs. Mode is included at startup.
