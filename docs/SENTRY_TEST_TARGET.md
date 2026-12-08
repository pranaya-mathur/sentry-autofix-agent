# Autofix test target (Mobcoder)

Dedicated demo path. **Not** production. The Autofix Agent itself is **not** instrumented with the Sentry SDK.

## Sentry project

| Field | Value |
|-------|-------|
| Organization slug | `mobcoder-j0` |
| Organization name | Mobcoder |
| Project slug | `autofix-test-target` |
| Platform | `python-fastapi` |
| Verification issue ID (display-name) | `7888429670` |
| Short ID | `AUTOFIX-TEST-TARGET-2` |
| Exception | `TypeError: 'NoneType' object is not subscriptable` |
| Culprit | `autofix_test_target.users.get_display_name` |
| Issue URL | https://mobcoder-j0.sentry.io/issues/7888429670/ |
| Release mapping | `autofix-test-target@1.0.0` → `9907e3abd69879cb0b74f99e081bcf446ae6b6f0` |
| Second demo issue ID (preference) | `7888501609` |
| Short ID | `AUTOFIX-TEST-TARGET-3` |
| Exception | `KeyError: 'theme'` |
| Culprit | `/users/{user_id}/preferences/{key}` |
| Issue URL | https://mobcoder-j0.sentry.io/issues/7888501609/ |
| Release mapping | `autofix-test-target@1.1.0` → `e4d6e2c45530b2ad1f17db9599fde05788b2bd91` |
| Defect branch | `demo/preference-defect-v1.1.0` |

## Independent GitHub test repository

| Field | Value |
|-------|-------|
| Repository | https://github.com/pranaya-mathur/autofix-test-target |
| Default branch | `main` |
| Visibility | private |
| Baseline SHA | `9907e3abd69879cb0b74f99e081bcf446ae6b6f0` |

This repository is **separate** from `pranaya-mathur/sentry-autofix-agent`.

Local mirror for FIXTURE convenience: `fixtures/autofix-test-target/`

- FastAPI app with intentional null-user defect
- Sentry SDK configured via local `.env` (`SENTRY_DSN` — not committed)
- Trigger: `GET /users/missing/display-name` → HTTP 500 → Sentry issue

## Autofix Agent wiring

`config/repositories.yaml` maps `mobcoder-j0` / `autofix-test-target` → GitHub `pranaya-mathur/autofix-test-target`.

Agent `.env` needs:

- `SENTRY_ORGANIZATION=mobcoder-j0`
- `SENTRY_API_TOKEN=<user auth token>` (see below)
- `GITHUB_TOKEN` or GitHub App credentials for remote clone / LIVE publish
- `LIVE_EXECUTION_AUTHORIZED=true` only for LIVE remote writes
- Optional: `SENTRY_WEBHOOK_SECRET` when using signed webhooks
- Optional: `COST_CEILING_USD=5` for controlled paid-inference demos

## Required API token scopes (minimum)

Create a **User Auth Token** (or Internal Integration) in Sentry with:

- `project:read`
- `event:read`
- `org:read`

Do **not** grant write/admin scopes for the Autofix Agent’s Sentry client.

UI path: Sentry → Settings → Auth Tokens → Create New Token → select the scopes above → save the token into local `.env` as `SENTRY_API_TOKEN` (never commit).

## Demo chain

Test app error → Sentry issue → Autofix Agent (API read) → remote GitHub clone → LLM investigation → minimal validated fix → GitHub PR on **autofix-test-target** → human review.
