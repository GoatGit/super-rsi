---
name: super-rsi
description: Bounded Recursive Self-Improvement (RSI) loop for codebase self-healing, performance optimization, and verifiable iterative engineering. Runs in isolated git worktrees with an immutable evaluation harness, adversarial counterexample generation, trust-region rollback, and four-tier lexicographic acceptance gates. Use when the user asks to iteratively fix stubborn or flaky bugs, self-heal failing tests, optimize latency/throughput/memory with benchmarks, or run an autonomous code improvement loop until verified stop criteria pass. Do not use for one-off feature work, trivial edits, read-only code reviews, or financial RSI technical indicators.
---

# Super RSI

## Overview

Treat autonomous code repair and performance optimization as **bounded, verifiable constrained optimization**, not as an open-ended "edit until it looks better" loop.

Two symmetric failures break naive self-improvement loops: **reward hacking** (weakening tests, hardcoding edge cases, cherry-picking noisy benchmark runs, or trading correctness/memory for speed) and **aimless churn** (oscillating between refactors without measurable gain). Super RSI prevents both by separating an **immutable exogenous evaluation layer** from an **isolated mutable worktree**, and gating every iteration on deterministic, non-compensatory verification.

Conceptual basis: the anti-sycophancy decision-optimization paper `如何拒绝AI谄媚人类.md` (`super-survey`), transferring Stackelberg bilevel incentive alignment, non-compensatory feasible set `F(C)`, primal column generation vs. dual cutting-plane separation, trust-region null-step rollback, proximal anti-chattering, and three-exit optimal stopping into verifiable software engineering.

## Two-Track Execution

Choose the track that matches the risk and workflow cost so daily iterations never bypass verification:

### Track A — Full Verified Track (`heal` / `perf` / `joint` / `harden`)

Use for performance tuning (requires multi-run Bootstrap 95% CI), stubborn/flaky bugs, core algorithm hardening, or risky refactors. Enforces full Stackelberg isolation (`git worktree` + SHA-256 frozen harness + rolling frontier + hard null-step rollback) via the 7-step Operating Order below.

### Track B — Quick Track (`audit-fix`)

Use for routine module polishing, multi-bug audit cleanup, UI/backend hardening passes, and pre-release checks where worktree setup and numeric `pred_gain` quantification create friction. Skips `init` worktrees and `pred_gain`, **but enforces 5 non-negotiable guardrails**:

1. **Ledger + Dual-Track Read-Only Adversarial Review**: Run `rsi_loop.py finding list <repo> --status open` (and check `wontfix` entries so settled product decisions are not re-flagged), then split read-only review across independent lenses (e.g., backend/runtime vs. frontend/UI or core vs. packaging) using `references/adversarial-probes.md` (including platform/async/cold-start red-line probes). Never edit before evidence is recorded.
2. **Persist Findings**: Record `P0`/`P1`/`P2` issues and `deferred`/`wontfix` rationale via `rsi_loop.py finding add/update` (`.super-rsi/findings.json` + `.super-rsi/findings.md`).
3. **Targeted Fix + Mandatory Regression Tests**: Fix prioritized `P0`/`P1` findings and add a deterministic regression test for each; never weaken existing assertions or swallow errors.
4. **Re-Review & Honest Boundary Disclosure**: Re-review the final diff, mark closed items `fixed`, and explicitly disclose any unrun checks or environment limits.
5. **Clean-Tree Release Preflight**: Before merging or releasing, run `rsi_loop.py preflight <repo> --cmd "<build>" --cmd "<test>" [--require-path ...]` to execute checks inside a clean `git archive HEAD` snapshot—100% blocking forgotten untracked files or missing release assets masked by a dirty local checkout.

## Operating Order (Full Verified Track)

Execute each iteration strictly in this non-commutative order. Writing a patch before freezing constraints and capturing baseline evidence is invalid.

1. **Project & Freeze (`Π_C`)** — Reconstruct the real engineering objective (root cause or end-to-end SLA, not cosmetic symptom removal). Initialize `.super-rsi/<run-id>/` and an isolated git worktree with `rsi_loop.py init`, then lock `immutable_paths` (tests, golden datasets, benchmark harness) with `rsi_loop.py freeze-eval`.
2. **Baseline Evidence (`M_E`)** — Never guess the root cause or bottleneck. Run `rsi_loop.py baseline` to prove deterministic bug reproduction (or flaky rate) and capture multi-run benchmark distributions plus profiler hotspots. If benchmark variance (`CV`) exceeds the noise threshold, stabilize the harness before optimizing.
3. **Primal Column Generation (`G`)** — Generate 2–3 distinct candidate strategies across abstraction levels (e.g., local guard vs. invariant fix; allocation removal vs. data-structure change vs. coupled algorithm+batching move). Register the chosen candidate's pre-commit hypothesis, expected gain `pred_gain`, and change budget (`max_files`, `max_loc`, `keep|narrow|pivot`) with `rsi_loop.py propose`.
4. **Edit Inside Isolated Worktree** — Implement the proposed change only inside the active branch worktree. Never touch frozen `immutable_paths`.
5. **Dual Cutting-Plane Separation (`A`)** — After baseline tests pass, attack your own patch. Construct concrete adversarial probes (boundary inputs, fuzz/property tests, concurrency/retry/partial failure, worst-case load distributions, or differential equivalence checks) using `references/adversarial-probes.md`. Any reproducible failure is an **active separating cut**: promote it into the frozen harness via `rsi_loop.py promote-cut` so every future round must pass it.
6. **Exogenous Verify & Trust-Region Gate (`S`)** — Run `rsi_loop.py verify` and `rsi_loop.py apply-decision`. The verifier checks SHA-256 integrity of frozen paths and evaluates the four-tier lexicographic gate (`references/gate-model.md`). If rejected, `apply-decision` executes a **null-step rollback** (`git reset --hard`), shrinks the trust-region radius, and logs the failure signature.
7. **Evolution, Onion-Peeling & Three-Exit Stop (`V`)** — Check `rsi_loop.py status`. After every accepted round, **re-profile the new branch `HEAD` frontier** (or target a new subsystem in `harden` mode) instead of stopping after the first low-hanging win. Use `--until-saturated` and/or `--min-rounds 2..3` when the user asks to broadly optimize or harden a repository without a fixed single-round stop criterion. Maintain up to 2–3 Pareto branch worktrees (`rsi_loop.py branch`) when exploring competing architectures, then stop at one of three exits.

## Exogenous Bilevel Boundary (Anti-Reward-Hacking)

The agent modifying code must never control the acceptance oracle:

- All edits happen inside `.super-rsi/<run-id>/worktrees/<branch>/`, never directly on the user's dirty working tree.
- `freeze-eval` records SHA-256 hashes of every file under `immutable_paths`. `verify` fails Tier 1 immediately (`immutable_eval_tampered`) if any frozen file is edited, deleted, or replaced.
- New regression tests or adversarial counterexamples belong in separate files and are locked via `promote-cut`, never by weakening existing assertions.
- Expected gain `pred_gain` must be recorded in `propose` *before* running `verify` so `rho_t = actual_gain / pred_gain` cannot be back-fitted.

## Four-Tier Lexicographic Gate

Lower tiers never compensate for higher-tier failures. Full formulas are in `references/gate-model.md`.

1. **Tier 1 — Hard Constraints `F(C)` (Pass/Fail)**: zero tampering of `immutable_paths` (ignoring build/dependency caches like `node_modules`/`dist`/`target`), optional `build_cmd` passes, frozen `test_cmd` passes, `diff_cmd` equivalence passes, all promoted counterexamples pass, and diff stays inside the declared change budget (unless explicitly declared `pivot`).
2. **Tier 2 — Trust-Region Gain & Statistical Significance**:
   - `heal`: `repro_cmd` passes `k/k` runs (`fail_rate` drops to `0`) with `rho_t >= eta1`. If no `repro_cmd` is set, baseline `test_cmd`/`build_cmd` must have actually failed (or a failing cut must be promoted with `--expect-fail`); already-green baselines are rejected.
   - `harden`: for green-baseline repos—requires promoting at least one failing adversarial cut via `promote-cut --expect-fail`, then fixing all cuts + frozen tests to green (`rho_t >= eta1`). Promoting a new `--expect-fail` cut re-opens the loop for multi-round hardening.
   - `perf` / `joint`: multi-run **Rolling Frontier Bootstrap 95% CI** — each candidate is compared against the branch's **current `HEAD` frontier** (`step_gain`, blocking regressions vs. earlier accepted rounds) while also tracking `cumulative_gain` against Round 0 baseline. Require `step_ci_low >= min_ci_gain` and `rho_t = step_gain / pred_gain >= eta1`.
3. **Tier 3 — Proximal Anti-Chattering & Net Value**: measured gain must exceed the proximal complexity penalty `penalty(files, loc, move_type)`. Large refactors (`pivot`) face a stricter barrier than surgical fixes (`keep`/`narrow`).
4. **Tier 4 — Independent Adversarial Review**: before merging the winning worktree back to the user's branch, run an independent review (prefer `super-code-review` if available) on `git diff <base_sha>..HEAD` and record the verdict with `rsi_loop.py record-review`. If the reviewer subagent fails or hits a turn limit, record `--status degraded` and **stop for human review**—never downgrade Tier 4 to self-review and auto-merge.

## Three-Exit Stopping Partition

1. **Standard Convergence (`final_ready`)**: all hard constraints pass, `accepted_rounds >= min_rounds`, and either the target SLA is met (`target_met`), the rolling frontier saturates with verified accepted gains (`--until-saturated` -> `saturated`), or `--max-rounds` is reached (`max_rounds_reached`). Deliver the winning branch diff, baseline-vs-final metrics, promoted regression tests, and rollback log.
2. **Bounded Escalation (`escalate`)**: consecutive null-step rollbacks reach the limit (`max_null_steps`, default 3) or profiling proves remaining gaps require external changes (API/schema/hardware/product tradeoffs). Stop editing and present a conditional decision tree with concrete tradeoffs for human approval.
3. **Continue (`continue`)**: positive net-value bottleneck or root cause remains within budget. Start the next round targeting the highest-value unresolved block—or bundle coupled changes (e.g., data structure + batch size) when single-dimension tweaks deadlock.

## CLI Quick Reference

Resolve `<skill-dir>` to the directory containing this `SKILL.md`:

```bash
python3 <skill-dir>/scripts/rsi_loop.py doctor <repo>
python3 <skill-dir>/scripts/rsi_loop.py init <repo> --mode perf --target "Cut parser P99" --until-saturated --min-rounds 2 [--max-rounds 5] [--run-root ~/.cache/super-rsi/repo] [--setup-cmd "pnpm install --frozen-lockfile --prefer-offline"]
python3 <skill-dir>/scripts/rsi_loop.py freeze-eval <run-dir> --immutable tests/ bench/ --build-cmd "pnpm build" --test-cmd "pytest" --bench-cmd "python3 bench/run.py"
python3 <skill-dir>/scripts/rsi_loop.py baseline <run-dir> --runs 7 --warmup 2 --timeout 300
python3 <skill-dir>/scripts/rsi_loop.py propose <run-dir> --round 1 --branch main --hypothesis "Replace O(n^2) scan with dict index" --pred-gain 0.25 --max-files 2 --max-loc 80 --move-type narrow --alternatives "Keep scan with memoization; Rewrite parser in C"
python3 <skill-dir>/scripts/rsi_loop.py verify <run-dir> --round 1 --branch main --runs 7 --warmup 2 --timeout 300
python3 <skill-dir>/scripts/rsi_loop.py apply-decision <run-dir> --round 1
python3 <skill-dir>/scripts/rsi_loop.py promote-cut <run-dir> --path tests/test_adversarial_r1.py --cmd "pytest tests/test_adversarial_r1.py" [--expect-fail]
python3 <skill-dir>/scripts/rsi_loop.py record-review <run-dir> --status approved --reviewer super-code-review --notes "No blocking findings"
python3 <skill-dir>/scripts/rsi_loop.py status <run-dir> --json
python3 <skill-dir>/scripts/rsi_loop.py report <run-dir> [--pr-markdown]
python3 <skill-dir>/scripts/rsi_loop.py cleanup <run-dir> [--keep-branch main] [--keep-logs]
python3 <skill-dir>/scripts/rsi_loop.py preflight <repo> [--ref HEAD] [--setup-cmd "..."] --cmd "vite build" --cmd "cargo check" [--require-path src/whats-new/2.0.0.json] [--fail-on-dirty]
python3 <skill-dir>/scripts/rsi_loop.py finding add <repo> --severity P0 --subsystem macos --summary "NSOpenPanel called off main thread" --evidence "src/dialog.rs:42"
python3 <skill-dir>/scripts/rsi_loop.py finding list <repo> --status open
python3 <skill-dir>/scripts/rsi_loop.py finding update <repo> --id F-001 --status fixed --evidence "dispatched to main queue + regression test"
```

## Hard Rules

- Never game `--target-gain` artificially low just to finish in 1 round; when asked to optimize or harden a codebase broadly, default to `--until-saturated` (or `--min-rounds 2`), isolate one clear hypothesis per round, and re-profile the new frontier after every accepted round.
- Never merge a worktree into the user's primary branch without explicit user confirmation; run `rsi_loop.py report <run-dir>` and present the verified diff, drift check, and evidence packet first.
- Never downgrade a blocked or timed-out Tier 4 independent reviewer into self-review and auto-merge; record `record-review --status degraded` and hand off to the user.
- Never re-run `verify` on an already-applied round; start `round + 1` so audit logs remain immutable.
- Never keep a zero-gain or unverified refactor ("cleaner code" without passing Tier 1–3 is a null step and must roll back).
- Never claim a speedup from a single run or unisolated noisy run; cite median, 95% Bootstrap CI lower bound, sample count, and `rho_t`.
- Never silence errors, skip tests, relax tolerances, or weaken assertions to pass Tier 1.
- Read `references/failure-modes.md` whenever a round fails twice in a row or a patch passes suspiciously fast.
