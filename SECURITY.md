# Security Policy

## Supported Versions

Only the latest revision on `main` receives security fixes.

| Version | Supported |
| --- | --- |
| `main` / latest | ✅ |
| older commits or tags | ❌ |

## Reporting a Vulnerability

Please report suspected vulnerabilities privately through [GitHub Security Advisories](https://github.com/GoatGit/super-rsi/security/advisories/new) rather than a public issue. Include affected files or CLI commands and minimal reproduction steps.

## Security Model & Trust Boundaries

Super RSI is a local, standard-library-only Python CLI plus Markdown skill instructions:

- **No network access**: `scripts/rsi_loop.py` performs local filesystem and `git` operations only.
- **Path containment**: `run-id` and branch names are restricted to safe lowercase slugs (`^[a-z0-9][a-z0-9_-]{0,47}$`), and `immutable_paths` / `promote-cut` paths are verified to stay within the target repository root.
- **Exogenous tamper resistance**: `freeze-eval` records SHA-256 digests of frozen test and benchmark files; `verify` rejects modified, deleted, or newly injected files inside frozen paths at Tier 1.
- **Shell command execution boundary**: `--test-cmd`, `--bench-cmd`, `--diff-cmd`, `--repro-cmd`, `--adversarial-cmd`, and `promote-cut --cmd` are executed via the local shell inside the isolated worktree. Treat these commands as operator-supplied trusted harness configuration—never pass untrusted third-party strings directly into these flags, and run untrusted repositories inside a container or OS sandbox.

## Out of Scope

- Arbitrary code execution inside a repository whose own test or benchmark suite is malicious; isolate untrusted repositories externally.
- Host agent runtime flaws or an agent ignoring `SKILL.md` instructions outside `scripts/rsi_loop.py`.
