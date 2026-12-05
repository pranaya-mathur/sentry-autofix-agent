# Sentry setup

## API access

1. Create an internal integration or auth token with issue/event read scope.
2. Set `SENTRY_BASE_URL` (default `https://sentry.io/api/0`), `SENTRY_ORGANIZATION`, `SENTRY_API_TOKEN`.

## Endpoints used

- `GET /issues/{issue_id}/`
- `GET /issues/{issue_id}/events/latest/`
- `GET /issues/{issue_id}/events/`

## Webhooks

1. Configure an Integration Platform webhook pointing to `POST /webhooks/sentry`.
2. Copy the Client Secret into `SENTRY_WEBHOOK_SECRET`.
3. Subscribe to `issue` (and optionally `error`) resources.

Signature: HMAC-SHA256 hex digest of the **raw body** using the client secret. Header: `Sentry-Hook-Signature`.

Unsigned webhooks are rejected outside FIXTURE mode.
