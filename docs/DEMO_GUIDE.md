# Demo guide

## Local FIXTURE demo (no credentials)

```bash
make setup
cp .env.example .env
make demo
```

This runs scenario `null_reference` end-to-end and prints a **SIMULATED** PR payload. Final state: `AWAITING_HUMAN_REVIEW`.

Other scenarios:

```bash
uv run sentry-autofix demo --scenario missing_key
uv run sentry-autofix demo --scenario operational
```

## Live demo checklist (authorized only)

1. Dedicated Sentry test project + GitHub test repo with branch protection.
2. Introduce a safe defect and capture a Sentry issue.
3. Configure `.env` for LIVE (`LIVE_EXECUTION_AUTHORIZED=true`).
4. Map the project in `config/repositories.yaml` (no production/client repos).
5. Run:

```bash
uv run sentry-autofix repair-run --issue <ID> --mode LIVE
```

6. Confirm a real PR exists and requires human approval.
7. Do **not** enable auto-merge.
