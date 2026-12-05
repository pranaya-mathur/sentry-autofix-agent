# Security

## Trust model

| Component | Trust |
|-----------|-------|
| API auth token | Trusted operator |
| Sentry webhook HMAC | Verified before processing (required outside FIXTURE) |
| GitHub App installation token | Trusted host publisher only |
| OpenAI API key | Trusted host agent only |
| Target repository code | Untrusted |
| Sentry issue payloads | Untrusted data |

## Controls implemented

- Webhook signature verification on raw body (`Sentry-Hook-Signature`)
- Secret redaction (tokens, keys, connection strings, emails)
- Tool path traversal / symlink escape blocking
- Argument-array process execution (no `shell=True`)
- Git hooks disabled in workspaces
- Docker isolation for DRY_RUN/LIVE untrusted tests (`no-new-privileges`, cap-drop, network none, non-root)
- Minimal-change + protected-path policy
- No merge/deploy APIs
- LIVE requires explicit authorization flag

## Residual risks

- Pattern redaction is incomplete by nature
- Docker is not a perfect multi-tenant boundary
- Branch protection checks depend on GitHub App permissions
- Prompt injection may still waste budget; it cannot grant unpublished tools or merge

## Reporting

Do not commit secrets. Rotate any credential that appears in logs or PRs.
