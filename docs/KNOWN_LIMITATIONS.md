# Known limitations

- LIVE gates G21–G24 require developer-authorized credentials and are not executed in this build.
- TypeScript support provides an adapter + fixture stub; Python E2E is the primary validated path.
- Release→commit mapping requires explicit `release_mappings` or `HEAD` for fixtures; no heuristic guessing.
- Secret redaction is best-effort.
- Docker isolation is necessary but not sufficient against determined multi-tenant adversaries.
- Scripted FIXTURE success is **not** proof of real LLM repair capability.
- Empty or flaky remote clone workflows for non-local repos are out of scope for the FIXTURE-first path.
