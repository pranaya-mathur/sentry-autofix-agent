# Autofix test target (Mobcoder)

Dedicated demo path. **Not** production. The Autofix Agent itself is **not** instrumented with the Sentry SDK.

## Sentry project

| Field | Value |
|-------|-------|
| Organization slug | `mobcoder-j0` |
| Organization name | Mobcoder |
| Project slug | `autofix-test-target` |
| Platform | `python-fastapi` |
| Verification issue ID | `7888429670` |
| Short ID | `AUTOFIX-TEST-TARGET-2` |
| Exception | `TypeError: 'NoneType' object is not subscriptable` |
| Culprit | `autofix_test_target.users.get_display_name` |
| Issue URL | https://mobcoder-j0.sentry.io/issues/7888429670/ |

## Local test application

Path: `fixtures/autofix-test-target/`

- FastAPI app with intentional null-user defect
- Sentry SDK configured via local `.env` (`SENTRY_DSN` — not committed)
- Trigger: `GET /users/missing/display-name` → HTTP 500 → Sentry issue

## Autofix Agent wiring

`config/repositories.yaml` maps `mobcoder-j0` / `autofix-test-target` → `fixtures/autofix-test-target`.

Agent `.env` needs:

- `SENTRY_ORGANIZATION=mobcoder-j0`
- `SENTRY_API_TOKEN=<user auth token>` (see below)
- Optional: `SENTRY_WEBHOOK_SECRET` when using signed webhooks

## Required API token scopes (minimum)

Create a **User Auth Token** (or Internal Integration) in Sentry with:

- `project:read`
- `event:read`
- `org:read`

Do **not** grant write/admin scopes for the Autofix Agent’s Sentry client.

UI path: Sentry → Settings → Auth Tokens → Create New Token → select the scopes above → save the token into local `.env` as `SENTRY_API_TOKEN` (never commit).

## Demo chain

Test app error → Sentry issue → Autofix Agent (API read) → git investigation → minimal validated fix → GitHub PR → human review.
