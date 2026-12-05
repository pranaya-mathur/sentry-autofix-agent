# Configuration

Canonical settings: `app/config/settings.py` via environment / `.env`.

See `.env.example` for all fields.

## Mode requirements

| Mode | Required |
|------|----------|
| FIXTURE | None beyond local paths / DB (SQLite default) |
| DRY_RUN | `OPENAI_API_KEY`, `SENTRY_API_TOKEN`, `SENTRY_ORGANIZATION` |
| LIVE | DRY_RUN requirements + GitHub App ID/installation/private key + `LIVE_EXECUTION_AUTHORIZED=true` |

## Repository mapping

`REPOSITORY_CONFIG_PATH` (default `config/repositories.yaml`) maps Sentry org/project → GitHub repo + local fixture path + execution policy.

## Policies

- `policies/default_repair.yaml`
- `policies/protected_paths.yaml`
- `policies/eligibility.yaml`
