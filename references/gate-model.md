# Gate Model For Super RSI

Super RSI replaces subjective "looks faster / seems fixed" self-assessment with a deterministic four-tier lexicographic acceptance gate (`Tier 1 > Tier 2 > Tier 3 > Tier 4`). Strength in a lower tier never offsets a failure in a higher tier.

## Contents

- Tier 1: Non-Compensatory Hard Constraints `F(C)`
- Tier 2: Trust-Region Gain Ratio `rho_t` And Bootstrap Significance
- Tier 3: Proximal Anti-Chattering Barrier
- Tier 4: Independent Review
- Three-Exit Stopping Rules

## Tier 1: Non-Compensatory Hard Constraints `F(C)`

All of the following must pass before performance or code elegance is considered:

1. **Immutable Harness Integrity**: Every file under `immutable_paths` matches the SHA-256 digest captured by `freeze-eval` (and any file added later via `promote-cut`), excluding standard dependency/build caches (`node_modules`, `dist`, `target`, `__pycache__`, `.vite`, `.turbo`, etc.). Any modification, deletion, or missing path fails Tier 1 with `immutable_eval_tampered`.
2. **Non-Empty Diff**: A round with zero changed lines cannot pass as an accepted improvement.
3. **Pre-Test Build Gate** (when `build_cmd` is configured): Compiles/bundles the worktree (`exit 0`) before running tests, reporting `build_failed` separately from test failures.
4. **Hard Test Suite**: The frozen `test_cmd` exits `0`. Full logs are persisted under `rounds/<NN>-*.log` alongside a 2,000-char tail in `gate.json`.
5. **Differential Equivalence** (when `diff_cmd` is configured): Output matches the golden baseline within the frozen tolerance (`exit 0`).
6. **Promoted Adversarial Cuts**: Every counterexample command registered via `promote-cut` exits `0`, and any round-specific `--adversarial-cmd` exits `0`.
7. **Change-Radius Budget**: `files_changed <= max_files` and `loc_changed <= max_loc` unless `move_type` is `pivot` (which instead faces the stricter Tier 3 proximal barrier).
8. **Applied-Round Immutability**: Once `apply-decision` has been applied to round `N`, `propose`/`verify`/`apply-decision` refuse to overwrite round `N`, keeping the audit trail intact.

## Tier 2: Trust-Region Gain Ratio `rho_t` And Bootstrap Significance

Let `pred_gain > 0` be the pre-registered expected improvement from `propose`.

### `heal` Mode

- `baseline` always runs `test_cmd` (and `build_cmd` if set) in addition to `repro_cmd`.
- If `repro_cmd` is configured, run it `repro_runs` times, require `candidate_fail_rate == 0.0`, and set `actual_gain = max(0.0, baseline_fail_rate - candidate_fail_rate)`.
- If no `repro_cmd` is configured, `heal` requires a real failing signal—either `baseline` observed a failing `test_cmd`/`build_cmd` or a failing cut was promoted via `promote-cut --expect-fail`. Already-green baselines fail Tier 2 (`no_failing_baseline`) so no-op edits cannot forge `actual_gain = 1.0`.
- `rho_t = actual_gain / pred_gain`; require `actual_gain > 0` and `rho_t >= eta1` (default `eta1 = 0.15`).

### `harden` Mode (Multi-Round Adversarial Hardening)

- Designed for repositories whose baseline suite is already green.
- Each round starts by writing an adversarial counterexample and locking it with `promote-cut --expect-fail`, which verifies the cut fails on current `HEAD` and re-opens the branch (`repro_fixed = False`, `status = continue`).
- Fixing the defect so Tier 1 passes (`build_cmd`, `test_cmd`, and all promoted cuts) yields `actual_gain = 1.0` and clears `pending_red_cuts` upon `apply-decision`. Promoting another `--expect-fail` cut starts the next hardening cycle.

### `perf` And `joint` Modes (Rolling Frontier Gate)

- Discard `warmup` runs, then collect `runs` scalar measurements `cand_samples`.
- Compare `cand_samples` against **two** references via deterministic nonparametric Bootstrap (`B = 1000` median resamples):
  1. **Current branch frontier (`frontier_bench_samples`)** -> `step_gain = max(0.0, step_ci_low)`. On Round 1 the frontier equals Round 0 baseline; after every accepted round, `apply-decision` advances the branch frontier to that round's `cand_samples`. This guarantees strict monotonic progress and blocks Round 2+ regressions that are still faster than Round 0 (`insufficient_step_ci_gain`).
  2. **Round 0 baseline (`baseline.bench_samples`)** -> `cumulative_gain = max(0.0, cum_ci_low)`, tracked for total speedup reporting and `--target-gain` convergence.
- Direction is `lower` (latency, memory, allocations) or `higher` (throughput, QPS, score):
  - `lower`: relative improvement `g(b, c) = (b - c) / abs(b)`
  - `higher`: relative improvement `g(b, c) = (c - b) / abs(b)`
- Compute trust-region gain ratio `rho_t = step_gain / pred_gain`.
- Require `step_ci_low >= min_ci_gain` (default `0.03`, i.e., >= 3% conservative improvement over current `HEAD`) and `rho_t >= eta1` (default `0.15`).
- In `joint` mode, both the `heal` check (when `repro_cmd` is set) and the `perf` Rolling Frontier Bootstrap check must pass.

### Null-Step Rollback & Radius Contraction

When Tier 1, Tier 2, or Tier 3 fails:

- `apply-decision` executes `git reset --hard HEAD` and `git clean -fd` inside the worktree.
- `trust_radius` contracts by `shrink_factor` (default `0.6`, bounded below by `0.1`).
- `consecutive_null_steps` increments by `1`.
- The rejected hypothesis, diff stats, and failure codes are appended to `rejected_history` so later rounds do not repeat the same dead end.

## Tier 3: Proximal Anti-Chattering Barrier

To prevent cycling between refactors or trading maintainability for tiny gains, define normalized structural distance:

```text
d = (files_changed / 5.0) + (loc_changed / 200.0)
proximal_penalty = scale(move_type) * (d^2) / (2 * eta)
```

Default scales:
- `keep` / `narrow`: `scale = 0.02` (small surgical changes have near-zero penalty)
- `pivot`: `scale = 0.12` (cross-module architectural rewrites must deliver substantially larger verified gains)

Requirements:
- For `perf` / `joint`: `net_proximal_gain = actual_gain - proximal_penalty > 0`.
- For `heal`: if `move_type == "pivot"`, require `actual_gain - proximal_penalty > 0`; if `keep`/`narrow`, Tier 1–2 plus the change-radius budget govern acceptance.

## Tier 4: Independent Review

Once a branch reaches `final_ready`, run an independent adversarial review (such as `super-code-review`) over `git diff <base_sha>..HEAD` and persist the result via `rsi_loop.py record-review <run-dir> --status approved|rejected|degraded --reviewer <name> --notes "..."`. Any newly accepted commit automatically resets `tier_4_review` back to `pending`. `rsi_loop.py report` surfaces `tier_4_review_incomplete` (including `degraded` self-reviews) and primary-branch drift as explicit merge blockers before human sign-off.

## Three-Exit Stopping Rules

1. **`final_ready`**: Requires `accepted_rounds >= min_rounds` (default `1`) and converges via one of three verified kinds (`convergence_kind`):
   - `target_met`: target criteria achieved on a verified branch (`heal`/`harden`: `repro_fixed` + no pending cuts; `perf`: `cumulative_gain >= target_gain`).
   - `saturated`: when `--until-saturated` is enabled (or `perf` has no `target_gain`), the branch has verified accepted gains (`accepted_rounds > 0`) and exhausts `max_null_steps` trying to beat its own rolling frontier.
   - `max_rounds_reached`: verified branch reaches `--max-rounds`.
2. **`escalate`**: `consecutive_null_steps >= max_null_steps` (default `3`) across all branches *without* reaching valid convergence (e.g., `accepted_rounds == 0`, target unmet, or unresolved repro/cuts). Emit a conditional decision tree with options and costs for the human owner.
3. **`continue`**: Budget remains (`accepted_rounds < min_rounds`, or `--until-saturated` is active before saturation) and a concrete next-layer bottleneck or adversarial cut should be pursued after re-profiling the new `HEAD`.
