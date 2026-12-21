# Changelog

All notable changes to Super RSI are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.0] - 2026-12-21

Two-track execution (`audit-fix` Quick Track), clean-tree `preflight`, cross-round `finding` ledger, and platform red-line probes driven by production Rust/Vite/macOS desktop feedback.

### Added

- **`preflight <repo>` clean-tree release gate**: exports `git archive <ref>` into an isolated temporary directory (zero local dirty/untracked leakage), verifies `--require-path` release assets, runs optional `--setup-cmd` and repeatable `--cmd` build/test checks, and supports `--fail-on-dirty`.
- **`finding <add|update|list|render>` lightweight cross-round ledger**: persists `P0`/`P1`/`P2` issues and `open`/`fixed`/`deferred`/`wontfix` product decisions (with rationale) in `.super-rsi/findings.json` (auto-excluded via `.git/info/exclude`) and auto-renders `.super-rsi/findings.md` so multi-round runs stop repeating old P2s or settled product changes.
- **Two-Track Execution (`audit-fix` Quick Track) in `SKILL.md`**: pairs the Full Verified Track (`heal`/`perf`/`joint`/`harden`) with a lightweight `audit-fix` track for routine module polishing while keeping 5 non-negotiable guardrails (ledger + dual-track read-only review, persisted findings, regression tests per P0/P1, honest boundary disclosure, clean-tree `preflight`).
- **Platform, Async & Runtime Red-Line Probes in `references/adversarial-probes.md`**: macOS AppKit main-thread & Mach-O `--timestamp --options runtime` codesign probes, Rust `tokio::select!` cancel-safety / duplicate-ID / UI unmount writeback probes, empty-DB/empty-gateway cold-start & protocol-drift probes, and LAN/CGNAT/IPv6 host validation probes.
- Regression tests in `tests/test_rsi_v5_preflight_findings.py`.

## [0.4.0] - 2026-12-19

True multi-round recursive improvement: rolling frontier gate & saturation stopping.

### Added

- **Rolling Frontier Gate (`step_gain` + `cumulative_gain`)**: each branch now tracks `frontier_bench_samples` (advanced automatically upon every accepted round). Tier 2 gates each new round against the branch's **current `HEAD` frontier** (`insufficient_step_ci_gain`) so Round 2+ cannot regress below Round 1 while still reporting cumulative Bootstrap 95% CI vs. Round 0 baseline.
- **Multi-round convergence controls**: `init --min-rounds N`, `--max-rounds M`, and `--until-saturated`. In saturation mode (or `perf` without a fixed `--target-gain`), `status` stays `continue` across rounds so the agent re-profiles the new frontier layer by layer and exits cleanly with `final_ready` (`convergence_kind: "saturated"`) once marginal gains exhaust `max_null_steps`.
- **Onion-peeling protocol in `SKILL.md` & `references/`**: forbids artificially low self-set `target_gain`, mandates re-profiling after every accepted round, and documents Failure Mode #14 (*One-Round Premature Stop & Frontier Regression*).
- Regression tests in `tests/test_rsi_v4_multiround.py` covering Round 2 regression blocking, saturation convergence, `--min-rounds`, and `--max-rounds`.

## [0.3.0] - 2026-12-18

Community adoption, instant demo, and multi-ecosystem packaging release.

### Added

- **`doctor <repo>` subcommand**: checks Python/Git readiness, detects repository stack (`pnpm-monorepo`, `node`, `python`, `rust`, `go`), flags dirty trees or prunable worktrees, and prints tailored starter commands.
- **`report --pr-markdown`**: renders a ready-to-paste GitHub PR Verification Evidence Table with baseline-vs-final metrics, 95% Bootstrap CI, `rho_t`, promoted cuts, rollback summary, Tier 4 status, and merge blockers.
- **10-second 4-act live demo (`examples/demo.py`)**: zero-dependency standalone showcase demonstrating benchmark tamper blocking, zero-gain rollback, adversarial cutting-plane capture, and verified >95% algorithmic speedup on real Python timings.
- **Real-world case studies (`docs/CASE_STUDIES.md`)**: verified self-bootstrapping metrics (2.21× speedup) and 5,889-test TypeScript/pnpm monorepo field findings.
- **Multi-ecosystem distribution**: PEP 621 `pyproject.toml` (`super-rsi` console script for `uvx`/`pip`), Claude Code plugin marketplace manifests (`.claude-plugin/plugin.json` & `.claude-plugin/marketplace.json`), GitHub Issue/PR templates, and macOS + live-demo CI jobs.

## [0.2.0] - 2026-12-18

Production monorepo hardening release driven by real-world field usage in multi-package TypeScript/pnpm repositories.

### Added

- **`harden` mode & `promote-cut --expect-fail`**: first-class multi-round adversarial hardening workflow for already-green codebases—verifies each promoted cut actually fails on current `HEAD`, re-opens the branch (`continue`), and clears `pending_red_cuts` upon accepted fix.
- **Monorepo isolation & bootstrap flags**: `init --run-root <dir>` (place heavy worktrees outside the repo tree), `init --base-ref <ref>`, `init --setup-cmd <cmd>` (replayed on `branch` unless `--skip-setup`), and automatic `.git/info/exclude` registration for `.super-rsi/` without modifying user `.gitignore`.
- **Pre-test build gate & full log capture**: `freeze-eval --build-cmd`, configurable `--timeout` across `init`/`baseline`/`branch`/`promote-cut`/`verify`, full stdout/stderr log files under `rounds/<NN>-*.log`, and expanded `2000`-char error tails in `gate.json`.
- **Lifecycle & audit governance commands**:
  - `record-review` (`approved` / `rejected` / `degraded`) with automatic reset to `pending` whenever new code is committed.
  - `report` generating a merge-readiness evidence packet with live primary-branch drift detection, dirty-tree check, and explicit `merge_blockers`.
  - `cleanup` safely removing isolated worktrees, temporary `rsi/<run-id>/*` branches (with `--keep-branch` / `--keep-logs`), and running `git worktree prune`.
- Regression test suite `tests/test_rsi_v2_features.py` covering every P0–P2 guard.

### Fixed

- **Green-baseline `heal` reward-hacking loophole**: `baseline` now executes `test_cmd`/`build_cmd` and records `has_failing_signal`; `verify` rejects `heal` runs with no failing baseline or promoted red cut (`no_failing_baseline`) instead of awarding `actual_gain = 1.0`.
- **Applied-round audit corruption**: `propose`, `verify`, and `apply-decision` now refuse to overwrite rounds that have already been applied, preventing post-commit `verify` calls from clobbering accepted `gate.json` files with `empty_diff`.
- **Git author identity preservation**: `_resolve_commit_env` now respects existing `git config user.name` / `user.email` instead of forcing `super-rsi <super-rsi@local>` on repositories that already have author identity configured.
- **Monorepo hash & diff safety**: expanded `IGNORED_HASH_PARTS` (`node_modules`, `dist`, `build`, `out`, `target`, `.vite`, `.turbo`, `.next`, `.nuxt`, `.wrangler`, `.venv`, etc.), preserved existing `immutable_paths` when `freeze-eval` is re-run without `--immutable`, and guarded binary untracked files in `collect_worktree_diff_stats`.

## [0.1.1] - 2026-12-17

Bootstrapped Super RSI self-optimization release (`self-opt-r1`).

### Fixed

- `cmd_promote_cut` now stages and commits promoted cut files individually via `git commit --only -- <path>` across every active branch worktree and syncs `head_sha`, preventing `null_step_rollback` (`git clean -fd`) from deleting frozen regression tests and causing `immutable_eval_tampered` deadlocks while keeping unrelated dirty edits unstaged.
- `run_shell_cmd` now catches `subprocess.TimeoutExpired` and returns a structured `CompletedProcess` with exit code `124` instead of crashing `verify` before `gate.json` is written.
- `collect_worktree_diff_stats` now parses `git diff --numstat -z HEAD` and `git status --porcelain -z` so filenames containing spaces, non-ASCII/CJK characters, or renames are counted accurately.

### Changed

- Optimized `bootstrap_relative_improvement` hot loop with pre-bound `rng.choices`, `sorted`, and inline odd/even median indexing, achieving a verified `54.25%`–`55.89%` latency reduction (~`2.21×` speedup, 95% Bootstrap CI) with zero third-party dependencies.

### Added

- Permanent adversarial cut regression test suite (`tests/test_rsi_self_cuts.py`) covering promoted-cut rollback survival, dirty-worktree isolation, command timeout exit code `124`, spaced/CJK filenames, and bootstrap median/zero-baseline edge cases.

## [0.1.0] - 2026-12-17

Initial public open-source release of Super RSI (`super-rsi`).

### Added

- `SKILL.md` and `agents/openai.yaml` defining the bounded, verification-gated Recursive Self-Improvement (RSI) workflow for codebase self-healing and performance optimization.
- Zero-dependency Python 3.9+ exogenous loop & gate CLI (`scripts/rsi_loop.py`) supporting `init`, `freeze-eval`, `baseline`, `branch`, `propose`, `promote-cut`, `verify`, `apply-decision`, and `status`.
- Stackelberg bilevel isolation: git worktree sandboxing, SHA-256 tamper verification on frozen tests/benchmarks, and pre-registered `pred_gain` / change budgets.
- Four-tier lexicographic acceptance gate: non-compensatory hard constraints `F(C)`, deterministic Bootstrap 95% CI & trust-region gain ratio `rho_t`, proximal anti-chattering barrier (`keep`/`narrow` vs. `pivot`), and Tier 4 independent review handoff.
- Dual cutting-plane counterexample promotion (`promote-cut`) with automatic synchronization across Pareto archive branches, plus hard null-step rollback (`git reset --hard`) and three-exit stopping (`final_ready`, `escalate`, `continue`).
- Reference guides: `references/gate-model.md`, `references/adversarial-probes.md`, and `references/failure-modes.md`.
- Bilingual documentation and end-to-end tutorials: `README.md`, `README.zh-CN.md`, `docs/TUTORIAL.md`, `docs/TUTORIAL.zh-CN.md`, `CONTRIBUTING.md`, `SECURITY.md`, and GitHub Actions CI matrix (Python 3.9–3.13).
- End-to-end git worktree regression test suite (`tests/test_rsi_loop.py`).
