# Acceptance criteria

Statuses: PASS | FAIL | BLOCKED | NOT RUN

| Gate | Description | Status | Evidence |
|------|-------------|--------|----------|
| G01 | Application starts | PASS | `from app.main import app` / verify |
| G02 | Configuration validation | PASS | `sentry-autofix config-validate` |
| G03 | Sentry integration contract tests | PASS | `tests/integration/test_sentry_client.py` |
| G04 | Webhook verification + dedupe | PASS | unit webhook + workflow duplicate tests |
| G05 | Repository mapping / revision | PASS | pipeline + config loader |
| G06 | Custom agent tool-calling engine | PASS | `tests/unit/test_agent_engine.py` |
| G07 | Agent terminates within limits | PASS | engine budget tests |
| G08 | Root cause evidence contract | PASS | tool `submit_root_cause` requires evidence IDs |
| G09 | Local patches apply | PASS | e2e fixture demo |
| G10 | Minimal-change policy rejects prohibited | PASS | `tests/unit/test_policy.py` + security |
| G11 | Fail-before / pass-after | PASS | e2e validation artifact |
| G12 | Existing tests executed | PASS | validation engine + e2e |
| G13 | Sandbox security controls | PASS | Docker available; isolation implemented |
| G14 | Validation artifact integrity | PASS | sha256 sidecar verify |
| G15 | GitHub publishing contracts | PASS | `tests/unit/test_github_publisher.py` |
| G16 | Duplicate publication prevented | PASS | fixture GitHub reconcile test |
| G17 | Protected-branch requirements | PASS (contract) | `verify_human_review_protection` |
| G18 | Persistent worker recovery | PASS | lease/claim integration tests |
| G19 | E2E deterministic fixture | PASS | `tests/e2e` + `make demo` |
| G20 | Adversarial security tests | PASS | `tests/security` |
| G21 | Real LLM evaluation | BLOCKED | needs OpenAI auth + spend approval |
| G22 | Real Sentry integration | BLOCKED | needs Sentry token/project |
| G23 | Real GitHub PR | BLOCKED | needs GitHub App + auth |
| G24 | Live human-review enforcement | BLOCKED | needs protected test repo |

Last local verify: see `artifacts/verify-report.json`.
