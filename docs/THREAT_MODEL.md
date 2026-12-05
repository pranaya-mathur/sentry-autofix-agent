# Threat model

## Assets

- GitHub write credentials
- Sentry / OpenAI credentials
- Target source integrity
- Validation artifact integrity
- Human review gate

## Adversaries

1. Attacker-controlled Sentry issue text / breadcrumbs
2. Malicious content in target repositories (comments, hooks, symlinks)
3. Compromised model output attempting tool misuse
4. Replay / duplicate webhook delivery

## Mitigations

- Untrusted data framing + redaction
- Strict tool allowlists per phase
- Path/symlink guards
- Disabled git hooks in workspaces
- Independent validator (model cannot self-certify PASS)
- Publisher verifies artifact hashes + mode + branch protection
- Deduplication fingerprints
- No merge capability

## Out of scope for v0.1

- Fully adversarial multi-tenant SaaS isolation
- Perfect secret detection
- Supply-chain attacks via base Docker images
