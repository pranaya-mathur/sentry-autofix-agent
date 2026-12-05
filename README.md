# Sentry Autofix Agent

Autonomous **Sentry → minimal validated fix → GitHub PR** agent. Humans exclusively review, approve, reject, and merge. The agent never merges or deploys.

## Quick start (FIXTURE — no credentials)

```bash
make setup
cp .env.example .env
make demo          # end-to-end simulated PR
make test
make verify
```

Requires Python 3.12, `uv`, Git, ripgrep. Docker recommended (required for DRY_RUN/LIVE untrusted execution).

## Execution modes

| Mode | External calls | Remote git writes |
|------|----------------|-------------------|
| `FIXTURE` (default) | None (scripted LLM + fixture Sentry/GitHub) | Local commit + **simulated** PR only |
| `DRY_RUN` | Real Sentry + LLM | None |
| `LIVE` | Real Sentry + LLM + GitHub | Branch + PR when `LIVE_EXECUTION_AUTHORIZED=true` |

## CLI

```bash
uv run sentry-autofix doctor
uv run sentry-autofix config-validate
uv run sentry-autofix demo --scenario null_reference
uv run sentry-autofix repair-run --issue <ID> --mode FIXTURE
uv run sentry-autofix repair-status <repair_id>
```

## API

- `GET /health`, `GET /ready`
- `POST /webhooks/sentry` (HMAC verified outside FIXTURE)
- `POST /v1/repairs`, `GET /v1/repairs/{id}`, evidence/patch/cancel (Bearer `API_AUTH_TOKEN`)

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md)
- [SECURITY.md](SECURITY.md)
- [AGENTS.md](AGENTS.md)
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md)
- [docs/SENTRY_SETUP.md](docs/SENTRY_SETUP.md)
- [docs/GITHUB_APP_SETUP.md](docs/GITHUB_APP_SETUP.md)
- [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md)
- [docs/ACCEPTANCE_CRITERIA.md](docs/ACCEPTANCE_CRITERIA.md)
- [docs/IMPLEMENTATION_REPORT.md](docs/IMPLEMENTATION_REPORT.md)

## macOS notes

- Use Python 3.12 (`brew install python@3.12`).
- Docker Desktop must be running for DRY_RUN/LIVE sandbox gates.
- FIXTURE validation uses the local uv interpreter for pytest speed; it does not claim Docker isolation for that path.
