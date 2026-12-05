# Architecture

## Shape

Modular monolith:

- FastAPI API (`app/main.py`)
- PostgreSQL-backed worker (`app/worker.py`) with `FOR UPDATE SKIP LOCKED` leases (SQLite fallback for FIXTURE)
- CLI (`app/cli.py`)

No Redis, Celery, Kafka, or microservices.

## Data flow

```text
Sentry webhook / CLI
        │
        ▼
   RepairJob (RECEIVED)
        │
        ▼
 Context → Eligibility → Repo resolve → Workspace
        │
        ▼
 Custom agent (tools) → root cause + unified diff
        │
        ▼
 Independent validation artifact (hash-backed)
        │
        ├── FIXTURE → local branch/commit + simulated PR
        ├── DRY_RUN → stop (no remote writes)
        └── LIVE → GitHub App push + PR + reviewers
                │
                ▼
        AWAITING_HUMAN_REVIEW
```

## Agent runtime

`AgentEngine` uses a provider interface (`LLMProvider`). Production path: OpenAI Responses API function calling. FIXTURE path: `DynamicScenarioProvider` scripted tool calls.

Application code owns workflow transitions. The model cannot transition job state or publish.

## Security boundaries

- Path sandboxing for tools
- Redaction before logs/LLM context
- Publisher credentials never enter the sandbox or tool surface
- Protected-path policy before allowlists
- Mode gates in `TrustedPublisher.allow` / `Settings.allow_remote_writes()`
