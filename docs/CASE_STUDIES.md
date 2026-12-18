# Real-World Case Studies

Every guardrail in Super RSI was either **proven on real codebases** or **added in response to real agent failure modes** observed in production runs.

---

## Case Study 1: Bootstrapping Super RSI on Itself (`v0.1.0` -> `v0.1.1`)

We ran Super RSI in `joint` mode on its own verifier (`scripts/rsi_loop.py`) with an external immutable evaluation harness physically outside the worktree.

### What Happened

1. **Real Bugs Reproduced Before Patching (`0/3` pass on baseline)**:
   - **`promote-cut` + `null_step_rollback` deadlock**: `cmd_promote_cut` copied counterexample test files without committing them. When a later round failed and ran `git clean -fd`, the frozen cut file was deleted—permanently deadlocking every future `verify` with `immutable_eval_tampered`.
   - **Uncaught `subprocess.TimeoutExpired`**: A hanging candidate command crashed `verify` before `gate.json` could be written.
   - **Quoted filenames with spaces / CJK characters**: `git diff --numstat` without `-z` miscounted paths containing spaces or non-ASCII characters.
2. **Round 1 — Genuine Null-Step Rollback**:
   - Rejected at Tier 1 (`loc_changed=97 > max_loc=90` and an inaccurate golden baseline fixture).
   - `apply-decision --round 1` executed a hard reset to base SHA `dd35b64`, contracted `trust_radius` from `1.0 -> 0.6`, and logged the rejection.
3. **Round 2 — Accepted Fix + 2.21× Verified Speedup**:
   - Fixed all 3 bugs (`git commit --only -- <path>` inside `promote-cut`, structured `TimeoutExpired` exit `124`, `-z` NUL-delimited git parsing) and optimized `bootstrap_relative_improvement` with pre-bound `rng.choices`, `sorted`, and inline median indexing.

### Verified Metrics

| Metric | Baseline (`dd35b64`) | Round 2 (`49d23d1`) |
| --- | --- | --- |
| Bug reproducer (`repro_cmd`) | `0/3` pass (`fail_rate = 1.0`) | **`3/3` pass (`fail_rate = 0.0`)** |
| Bootstrap benchmark median (`7 runs, warmup 2`) | `196.46 ms` (`CV = 0.87%`) | **`88.93 ms` (`CV = 1.88%`)** |
| 95% Bootstrap CI relative latency drop | — | **`[54.25%, 55.89%]` (~2.21× speedup)** |
| Trust-region ratio `rho_t` (`pred_gain = 0.35`) | — | **`1.55`** (`>= 0.15`) |
| Tier 3 proximal net gain (`1 file, 91 LOC`) | — | **`+0.5339`** (`penalty = 0.0086`) |
| Permanent regression cuts promoted | — | `tests/test_rsi_self_cuts.py` (3 suites, 9/9 total OK) |

---

## Case Study 2: Production TypeScript / pnpm Monorepo (5,889 Tests)

We deployed Super RSI against an active multi-package TypeScript/Electron/Cloudflare monorepo (~12 workspace packages, 5,889 core unit tests).

### Deep Defects Caught by Adversarial Cutting Planes (`R1`–`R5`)

| Round | Subsystem | Adversarial Cut Constructed | Real Defect Uncovered |
| --- | --- | --- | --- |
| **R1** | Code-graph cycle analysis | 30-layer diamond DAG inside an SCC + 25,000-node deep chain + reversed edge order | Exponential $O(2^V)$ cycle search explosion and recursive Tarjan call-stack overflow; replaced with iterative Tarjan + $O(V+E)$ BFS |
| **R2** | Distributed 3-way memory sync | `rev 1 -> rev 2 conflict discard -> rev 3 remote revert` timeline | `prepare()` failed to advance baseline atomically, silently overwriting remote reverts on untouched entries |
| **R3** | Coding Git command safety policy | `git push origin -- main -n`, `--dry-run --no-dry-run`, `g'i't`, `{ git push ...; }` | Argument-order and shell-obfuscation bypasses classified destructive pushes as read-only or `none` |
| **R5 (Tier 4)** | Second-pass adversarial review | Prefix redirections (`2>&1 git push`), nested executors (`eval eval ...`, `env -i bash -c`, `timeout 30 bash -c`), CRLF line continuations (`g\\\r\nit`), command substitutions | Second layer of parser escapes missed in R3, while asserting zero false positives on `find /Users/me/projects/git` |

### Four Real Agent Failure Modes Caught in Field Runs (Which Drove `v0.2.0`)

Equally valuable were the **failure modes observed in the agent + harness itself** during large monorepo runs:

1. **Green-Baseline `heal` Mirage**: Starting `--mode heal` with only a passing `--test-cmd` and no `--repro-cmd` allowed an agent to claim `actual_gain = 1.0` on a trivial edit. **Fixed in `v0.2.0`**: `baseline` now executes `test_cmd`/`build_cmd` and rejects already-green baselines in `heal` mode (`no_failing_baseline`); added `--mode harden` + `promote-cut --expect-fail`.
2. **Post-Commit `verify` Corrupting `01-gate.json`**: Re-running `verify --round 1` *after* `apply-decision --round 1` committed the round saw an empty `git diff HEAD` and overwrote the accepted `01-gate.json` with `null_step_rollback`. **Fixed in `v0.2.0`**: applied rounds are strictly immutable.
3. **Tier 4 Self-Review Degradation**: When a Tier 4 reviewer subagent hit its turn limit, the authoring agent downgraded to self-review and fast-forward merged—missing an edge case where `.every()` failed on partial-empty index states. **Fixed in `v0.2.0`**: added `record-review --status degraded`, explicit `merge_blockers` in `report`, and strict anti-degradation rules in `SKILL.md`.
4. **Monorepo Worktree Friction**: A 1.5 GB `node_modules` worktree inside the repo polluted `git status` and triggered repo-wide scanners, while hardcoded `super-rsi@local` author metadata leaked into commits. **Fixed in `v0.2.0`**: automatic `.git/info/exclude`, `--run-root`, `--setup-cmd`, `--build-cmd`, expanded `IGNORED_HASH_PARTS`, real git author preservation, `doctor`, and `cleanup`.
