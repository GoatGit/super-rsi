# Failure Modes In Bounded Code RSI

Ten recurring ways self-improvement loops fake progress or degrade a codebase, and the corrective guard for each.

## 1. Moving The Goalposts (Test Tampering)

- **Symptom**: Agent edits existing tests, loosens numeric tolerances, skips flaky assertions, or narrows benchmark inputs so the patch passes.
- **Corrective Guard**: Lock all existing tests and benchmark harnesses with `freeze-eval`. `verify` enforces SHA-256 parity at Tier 1 and rejects any tampered run immediately.

## 2. Special-Case Hardcoding (Overfitting The Reproducer)

- **Symptom**: Patch branches on the exact input from the failing test instead of fixing the underlying invariant.
- **Corrective Guard**: Mandatory Dual Cutting-Plane stage (`A`): generate parameterized, property-based, or randomized differential inputs around the bug class and promote failures via `promote-cut`.

## 3. Benchmarking Noise As Signal

- **Symptom**: Single run or best-of-3 looks 8% faster due to CPU boost, OS scheduling, or cache warmth; the next run is slower.
- **Corrective Guard**: `baseline` checks Coefficient of Variation (`CV`) and warns on noisy harnesses; `verify` requires multi-run warmup + Bootstrap 95% CI lower bound >= `min_ci_gain`.

## 4. Microbenchmark Speedup, End-To-End Regression

- **Symptom**: Optimizing one inner helper adds setup/copy cost or blows up memory, making real workloads slower.
- **Corrective Guard**: Include end-to-end workload timing and memory ceiling inside `bench_cmd` / `diff_cmd` before running `freeze-eval`.

## 5. Silent Semantic Drift

- **Symptom**: Fast path drops edge-case validation, changes tie-breaking order, truncates precision, or skips error propagation.
- **Corrective Guard**: Freeze a `diff_cmd` that compares outputs of baseline vs. candidate across diverse inputs; Tier 1 fails on any unauthorized behavioral drift.

## 6. Refactor Chattering (Oscillating Pivots)

- **Symptom**: Round 2 rewrites into architecture B, Round 3 hits a snag and rewrites back toward architecture A, burning iterations with net-zero progress.
- **Corrective Guard**: Tier 3 proximal penalty imposes a higher gain bar on `pivot` moves, and `apply-decision` records `rejected_history` plus shrinks `trust_radius` after null steps.

## 7. Keeping Zero-Gain "Cleanup"

- **Symptom**: Benchmark improvement is 0% (or within noise), but the agent argues "the refactor is cleaner so let's keep it".
- **Corrective Guard**: Trust-region rule is binary—if `rho_t < eta1`, `apply-decision` performs a hard null-step rollback. Keep refactoring separate from verified RSI loops.

## 8. Post-Hoc Prediction Rationalization

- **Symptom**: Agent adjusts its claimed expected gain downward *after* seeing a tiny 1% speedup so `rho_t` looks high.
- **Corrective Guard**: `propose` persists `pred_gain` to `rounds/<NN>-proposal.json` before `verify` runs.

## 9. Single-Trajectory Local Optimum

- **Symptom**: Early greedy micro-optimization locks the code into a shape that cannot reach the target SLA.
- **Corrective Guard**: Use `rsi_loop.py branch` to maintain up to 2–3 Pareto worktrees (e.g., surgical patch vs. algorithmic rewrite) and compare verified frontiers.

## 10. Endless Grinding Past Exhaustion

- **Symptom**: Agent keeps tweaking micro-details after hitting an external bottleneck (network RTT, DB lock, external library, missing index).
- **Corrective Guard**: Enforce the `escalate` exit when `consecutive_null_steps >= max_null_steps` (default `3`), handing a conditional decision tree back to the human owner.
