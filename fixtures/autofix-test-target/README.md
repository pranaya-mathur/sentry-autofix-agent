# Autofix Test Target

Dedicated lightweight FastAPI app used only for Sentry Autofix demos.

- **Not** the Autofix Agent
- Contains a reproducible `TypeError` when resolving a missing user's display name
- Reports errors to the `autofix-test-target` Sentry project

## Run

```bash
cd fixtures/autofix-test-target
cp .env.example .env   # set SENTRY_DSN
uv sync
uv run uvicorn autofix_test_target.main:app --app-dir src --port 8099
curl -sS http://127.0.0.1:8099/users/missing/display-name
```
