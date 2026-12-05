# Evaluation harness notes

Engineering correctness (API, workflow, tools, policy, sandbox, publishing) is measured by pytest.

AI repair capability must **not** be inferred from scripted FIXTURE runs.

Authorized evaluation command (when credentials available):

```bash
EXECUTION_MODE=DRY_RUN LIVE_EXECUTION_AUTHORIZED=false \
  uv run sentry-autofix repair-run --issue <id> --mode DRY_RUN
```

Capture numerators/denominators manually from job records: eligible, reproduced, validated, escalated, tokens, duration.

Never claim a success rate from scripted fixtures.
