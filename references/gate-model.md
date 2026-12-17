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

1. **Immutable Harness Integrity**: Every file under `immutable_paths` matches the SHA-256 digest captured by `freeze-eval` (and any file added later via `promote-cut`). Any modification, deletion, or missing path fails Tier 1 with `immutable_eval_tampered`.
2. **Non-Empty Diff**: A round with zero changed lines cannot pass as an accepted improvement.
3. **Hard Test Suite**: The frozen `test_cmd` exits `0`.
4. **Differential Equivalence** (when `diff_cmd` is configured): Output matches the golden baseline within the frozen tolerance (`exit 0`).
5. **Promoted Adversarial Cuts**: Every counterexample command registered via `promote-cut` exits `0`, and any round-specific `--adversarial-cmd` exits `0`.
6. **Change-Radius Budget**: `files_changed <= max_files` and `loc_changed <= max_loc` unless `move_type` is `pivot` (which instead faces the stricter Tier 3 proximal barrier).

## Tier 2: Trust-Region Gain Ratio `rho_t` And Bootstrap Significance

Let `pred_gain > 0` be the pre-registered expected improvement from `propose`.

### `heal` Mode

- If `repro_cmd` is configured, run it `repro_runs` times.
- Require `candidate_fail_rate == 0.0` (passes `k/k` times, eliminating flaky luck).
- `actual_gain = max(0.0, baseline_fail_rate - candidate_fail_rate)`.
- `rho_t = actual_gain / pred_gain`.
- Require `actual_gain > 0` and `rho_t >= eta1` (default `eta1 = 0.15`).

### `perf` And `joint` Modes

- Discard `warmup` runs, then collect `runs` scalar measurements `cand_samples` (compared against `base_samples` from `baseline`).
- Direction is `lower` (latency, memory, allocations) or `higher` (throughput, QPS, score):
  - `lower`: relative improvement `g(b, c) = (b - c) / abs(b)`
  - `higher`: relative improvement `g(b, c) = (c - b) / abs(b)`
- Run a deterministic-seed nonparametric **Bootstrap** (`B = 1000` resamples of medians from `base_samples` and `cand_samples`) to obtain `[ci_low, ci_high]` for the 95% confidence interval of relative improvement.
- Set conservative realized gain `actual_gain = max(0.0, ci_low)`.
- Compute trust-region gain ratio `rho_t = actual_gain / pred_gain`.
- Require `ci_low >= min_ci_gain` (default `0.03`, i.e., >= 3% conservative improvement) and `rho_t >= eta1` (default `0.15`).
- In `joint` mode, both the `heal` check (when `repro_cmd` is set) and the `perf` Bootstrap check must pass.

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

Once a branch reaches `final_ready`, run an independent adversarial review (such as `super-code-review`) over `git diff <base_sha>..HEAD` before merging back to the user's primary branch.

## Three-Exit Stopping Rules

1. **`final_ready`**: Latest accepted round meets the target goal (`heal`: `repro` 100% green + all tests/cuts pass; `perf`: target gain met or remaining profiled hotspots have `NV <= 0`).
2. **`escalate`**: `consecutive_null_steps >= max_null_steps` (default `3`), or baseline variance cannot be controlled, or the bottleneck lies outside code scope (schema, protocol, external service, hardware). Emit a conditional decision tree with options and costs for the human owner.
3. **`continue`**: Budget remains, `consecutive_null_steps < max_null_steps`, and a concrete higher-value block (or coupled joint block) exists.
