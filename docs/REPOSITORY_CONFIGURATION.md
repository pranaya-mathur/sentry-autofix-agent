# Repository configuration

File: `config/repositories.yaml`

Each entry must uniquely match a Sentry organization + project. Ambiguous or missing matches escalate.

Fields:

- `sentry.organization` / `sentry.project` / `environments`
- `github.owner` / `repository` / `target_branch` / `reviewers`
- `local.path` — required for FIXTURE; used as clone source for local demos
- `execution.language` — `python` (primary) or `typescript` adapter
- `execution.test_commands` / `lint_commands` — argv arrays; `{python}` expands to host interpreter (or `python` in Docker)
- `execution.allowed_source_paths` / `allowed_test_paths`
- `policy` overrides for max files/lines
- `release_mappings` — map Sentry release strings to commit SHAs or `HEAD`

Never guess a repository. Never modify unauthorized repos.
