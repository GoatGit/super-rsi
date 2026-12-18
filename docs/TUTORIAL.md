# Super RSI Step-by-Step Tutorial

Language: English | [中文教程](TUTORIAL.zh-CN.md)

This tutorial walks through three complete, runnable scenarios using `scripts/rsi_loop.py`, followed by practical harness recipes for Python, Go, Rust, and Node.js repositories, Tier 4 review integration, and safe merge/cleanup commands.

## Contents

- [Walkthrough 1: Performance Optimization (`perf`)](#walkthrough-1-performance-optimization-perf)
- [Walkthrough 2: Self-Healing + Adversarial Cut Promotion (`heal`)](#walkthrough-2-self-healing--adversarial-cut-promotion-heal)
- [Walkthrough 3: Pareto Branches, Proximal Barrier & Escalation](#walkthrough-3-pareto-branches-proximal-barrier--escalation)
- [Writing Low-Variance Benchmarks & Equivalence Checks](#writing-low-variance-benchmarks--equivalence-checks)
- [Tier 4 Review, Safe Merge & Worktree Cleanup](#tier-4-review-safe-merge--worktree-cleanup)
- [Troubleshooting Common Gate Rejections](#troubleshooting-common-gate-rejections)

---

## Walkthrough 1: Performance Optimization (`perf`)

Suppose your repository `/tmp/demo-perf` has an `O(n²)` lookup in `src/matcher.py`, unit tests in `tests/`, and a benchmark script `bench/run.py` that prints `latency_ms=<float>`.

### Step 1: Initialize an isolated run (`Π_C`)

```bash
RSI="python3 /path/to/super-rsi/scripts/rsi_loop.py"
REPO="/tmp/demo-perf"

$RSI init "$REPO" \
  --mode perf \
  --run-id matcher-speedup \
  --target "Reduce matcher median latency by at least 40%" \
  --direction lower \
  --metric-name latency_ms \
  --target-gain 0.40 \
  --eta 0.5 \
  --max-null-steps 3
```

What happened:
- Created `$REPO/.super-rsi/matcher-speedup/state.json` pinned to your current `HEAD` commit (`base_sha`).
- Created an isolated git worktree at `$REPO/.super-rsi/matcher-speedup/worktrees/main` on branch `rsi/matcher-speedup/main`. Your primary checkout is untouched.

### Step 2: Freeze the evaluation oracle (`freeze-eval`)

```bash
RUN_DIR="$REPO/.super-rsi/matcher-speedup"

$RSI freeze-eval "$RUN_DIR" \
  --immutable tests bench \
  --test-cmd "pytest -q" \
  --bench-cmd "python3 bench/run.py" \
  --diff-cmd "python3 bench/check_equivalence.py" \
  --metric-regex "latency_ms=([0-9.]+)"
```

`freeze-eval` records SHA-256 digests of every file under `tests/` and `bench/`. If any later edit modifies a test, loosens a tolerance, or drops a hidden file inside `tests/` or `bench/`, Tier 1 rejects the round immediately with `immutable_eval_tampered`.

### Step 3: Capture baseline distribution (`M_E`)

```bash
$RSI baseline "$RUN_DIR" --runs 7 --warmup 2 --max-cv 0.15
```

Inspect `rounds/00-baseline.json`. Check two things before writing any code:
1. `bench_stats.median` and `bench_stats.p95` match your profiler findings.
2. `warnings` is empty. If you see `noisy_baseline: benchmark CV=... exceeds max_cv=0.15`, **stop and stabilize the benchmark first** (more workload per run, fixed random seed, disable background CPU hogs, increase `--warmup`).

### Step 4: Pre-register a proposal (`G`)

Before touching any code, register the chosen strategy, alternative options considered, expected improvement (`--pred-gain`), and change budget:

```bash
$RSI propose "$RUN_DIR" \
  --round 1 \
  --branch main \
  --hypothesis "Pre-index rules by key prefix to drop O(n^2) matching to O(n)" \
  --pred-gain 0.45 \
  --move-type narrow \
  --max-files 2 \
  --max-loc 60 \
  --alternatives "Memoize individual queries with lru_cache; Rewrite matcher in Rust extension"
```

Because `pred_gain` is written to `rounds/01-proposal.json` before verification, it cannot be retroactively lowered to inflate `rho_t`.

### Step 5: Edit inside the isolated worktree

Make your code changes **only** inside:

```text
/tmp/demo-perf/.super-rsi/matcher-speedup/worktrees/main/src/matcher.py
```

### Step 6: Run exogenous four-tier verification (`S`)

Optionally pass `--adversarial-cmd` to stress worst-case inputs (skewed keys, cold cache, large payloads):

```bash
$RSI verify "$RUN_DIR" \
  --round 1 \
  --branch main \
  --runs 7 \
  --warmup 2 \
  --eta1 0.15 \
  --min-ci-gain 0.03 \
  --adversarial-cmd "python3 bench/stress_worst_case.py" \
  --json
```

How to read the key fields of `rounds/01-gate.json`:

| Field | Meaning |
|---|---|
| `lexicographic_gate.tier_1_hard_constraints` | `true` only if hashes match, diff is non-empty & in budget, and tests/diff/cuts all exited `0`. |
| `bench_eval.bootstrap.ci_low` | Conservative 95% Bootstrap lower bound of relative improvement (1,000 resamples). |
| `actual_gain` | `max(0.0, ci_low)` — used instead of the optimistic single best run. |
| `rho_t` | `actual_gain / pred_gain`. Must clear `--eta1` (default `0.15`). |
| `proximal.net_proximal_gain` | `actual_gain - penalty`. Must be `> 0`. |
| `decision` | `accept` or `null_step_rollback`. |

### Step 7: Commit or roll back (`apply-decision`) and check exit (`V`)

```bash
$RSI apply-decision "$RUN_DIR" --round 1
$RSI status "$RUN_DIR" --json
```

- If `decision == "accept"`, the worktree changes are committed to `rsi/matcher-speedup/main` and `status` reports `"exit": "final_ready"` once `best_gain >= target_gain` (`0.40`).
- If `decision == "null_step_rollback"`, `apply-decision` runs `git reset --hard HEAD`, cleans untracked files, shrinks `trust_radius`, and appends the failure reason to `rejected_history`.

---

## Walkthrough 2: Self-Healing + Adversarial Cut Promotion (`heal`)

This walkthrough shows how Dual Cutting-Plane Separation (`A`) catches special-case hardcoding and permanently strengthens the hard-constraint set `F(C)`.

### Step 1: Initialize `heal` mode and lock the reproducer

```bash
$RSI init "$REPO" \
  --mode heal \
  --run-id fix-divzero \
  --target "Eliminate ZeroDivisionError in safe_divide across all zero denominators"

RUN_DIR="$REPO/.super-rsi/fix-divzero"

$RSI freeze-eval "$RUN_DIR" \
  --immutable tests \
  --test-cmd "pytest -q" \
  --repro-cmd "pytest -q tests/test_repro_divzero.py"

$RSI baseline "$RUN_DIR" --repro-runs 3
```

Confirm `baseline.repro.fail_rate` is `> 0.0` (e.g., `1.0` for deterministic bugs, or `0.33–1.0` for flaky bugs).

### Step 2: Round 1 fails an adversarial cut

Suppose Round 1 introduces a narrow patch that passes `test_repro_divzero.py` (which tests `safe_divide(10, 0)`), so you attack it with an adversarial probe testing negative and zero numerators:

```bash
$RSI propose "$RUN_DIR" --round 1 --hypothesis "Guard zero denominator" --pred-gain 1.0 --move-type narrow
# ... edit worktree ...

$RSI verify "$RUN_DIR" \
  --round 1 \
  --repro-runs 3 \
  --adversarial-cmd "python3 -c 'import src.app as a; assert a.safe_divide(-5, 0) is None and a.safe_divide(0, 0) is None'" \
  --json
```

If the probe fails, Tier 1 reports `active_separating_cut`. Roll back Round 1:

```bash
$RSI apply-decision "$RUN_DIR" --round 1
```

### Step 3: Promote the counterexample into frozen `F(C)`

Write the minimal deterministic regression test into a dedicated file inside the worktree (e.g., `tests/test_rsi_cut_r01.py`), then lock it across all branches:

```bash
$RSI promote-cut "$RUN_DIR" \
  --branch main \
  --path tests/test_rsi_cut_r01.py \
  --cmd "pytest -q tests/test_rsi_cut_r01.py"
```

What `promote-cut` does automatically:
1. Computes the SHA-256 hash of `tests/test_rsi_cut_r01.py` and adds it to `frozen_eval.hashes`.
2. Copies the file to every sibling Pareto worktree so competing branches face the exact same invariant.
3. Appends `pytest -q tests/test_rsi_cut_r01.py` to `frozen_eval.promoted_cuts` so every future `verify` runs it at Tier 1.

### Step 4: Round 2 fixes the invariant cleanly

Propose Round 2, implement the true invariant fix (`if b == 0: return None`), run `verify --round 2 --repro-runs 5`, then `apply-decision --round 2`. `status` now returns `"exit": "final_ready"`.

---

## Walkthrough 3: Pareto Branches, Proximal Barrier & Escalation

When you are unsure whether a surgical tweak or an architectural rewrite (`pivot`) is better, avoid locking into a single trajectory:

```bash
# Fork a second Pareto branch from baseline (capped by --max-branches, default 3)
$RSI branch "$RUN_DIR" batched-rewrite --from-branch main
```

Now you have two independent worktrees:
- `worktrees/main` — try `--move-type narrow` (low proximal scale `0.02`, strict `--max-files` / `--max-loc`).
- `worktrees/batched-rewrite` — try `--move-type pivot` (skips the hard `max_files`/`max_loc` cap, but faces the 6× steeper Tier 3 proximal penalty `scale = 0.12`).

If a large `pivot` rewrite edits 300 lines across 4 files for only a 4% speedup:
- Tier 1 passes (tests green).
- Tier 2 passes (`ci_low = 0.04 >= 0.03`).
- **Tier 3 rejects** (`proximal_barrier_failed`: `actual_gain <= proximal_penalty`), preventing maintainability loss for marginal gain.

If every active branch accumulates `max_null_steps` consecutive rollbacks (default `3`), `status` switches to:

```json
{
  "three_exit": {
    "exit": "escalate",
    "reason": "all branches reached max_null_steps (3); hand conditional tradeoffs to human owner"
  }
}
```

At that point, inspect `state.json["rejected_history"]` and present the user with concrete options (e.g., adding a DB index, changing an API contract to support batching, or relaxing a constraint).

---

## Writing Low-Variance Benchmarks & Equivalence Checks

A noisy benchmark destroys trust-region gating. Follow three rules:
1. Run enough inner iterations per invocation so each sample takes **100–500 ms** (amortizing process startup).
2. Fix random seeds and input fixtures on disk or in code.
3. Print one clean `key=value` line at the end matching `--metric-regex`.

### Python (`bench/run.py`)

```python
import time
from src.matcher import match_all

FIXTURES = [("key_%d" % i, i) for i in range(2000)]

t0 = time.perf_counter()
for _ in range(20):
    match_all(FIXTURES, "key_1999")
elapsed_ms = (time.perf_counter() - t0) * 1000.0
print(f"latency_ms={elapsed_ms:.4f}")
```

### Go (`--metric-regex "([0-9.]+)\s+ns/op"`)

```bash
go test -run=^$ -bench=BenchmarkMatcher -benchtime=300ms ./pkg/matcher
```

### Rust (`--metric-regex "time:\s+\[[0-9.]+\s+\w+\s+([0-9.]+)"`)

```bash
cargo bench --bench matcher_bench -- --noplot
```

### Node.js (`bench/run.mjs`)

```javascript
import { performance } from "node:perf_hooks";
import { parsePayload } from "../src/parser.js";

const payload = "x".repeat(50_000);
const t0 = performance.now();
for (let i = 0; i < 200; i++) parsePayload(payload);
console.log(`latency_ms=${(performance.now() - t0).toFixed(4)}`);
```

### Differential Equivalence Script (`bench/check_equivalence.py`)

Before running `freeze-eval`, dump golden outputs from the unmodified baseline once (e.g. `bench/golden.json`), then freeze both `bench/golden.json` and `bench/check_equivalence.py`:

```python
import json
from pathlib import Path
from src.matcher import match_all

golden = json.loads(Path("bench/golden.json").read_text(encoding="utf-8"))
for case in golden:
    actual = match_all(case["items"], case["target"])
    assert actual == case["expected"], f"mismatch on {case['id']}: {actual!r} != {case['expected']!r}"
```

---

## Walkthrough 4: Large Monorepo Adversarial Hardening (`harden` Mode, `v0.2+`)

When your repository's test suite is already green (e.g., a multi-package pnpm/TypeScript or Rust monorepo) and you want multi-round adversarial bug hunting:

```bash
# 1. Inspect repo readiness & auto-detected commands
python3 "$RSI" doctor "$REPO"

# 2. Initialize outside the repo tree so heavy node_modules/target caches never trigger repo scanners
python3 "$RSI" init "$REPO" \
  --mode harden \
  --run-id mono-harden \
  --run-root "$HOME/.cache/super-rsi" \
  --setup-cmd "pnpm install --frozen-lockfile --prefer-offline" \
  --target "Harden parser and sync edge cases across multiple adversarial cuts"

RUN_DIR="$HOME/.cache/super-rsi/mono-harden"
WT="$RUN_DIR/worktrees/main"

# 3. Freeze test paths + pre-test build gate (node_modules & dist are automatically ignored)
python3 "$RSI" freeze-eval "$RUN_DIR" \
  --immutable packages/core/src/parser \
  --build-cmd "pnpm --filter @app/core build" \
  --test-cmd "pnpm --filter @app/core test"

python3 "$RSI" baseline "$RUN_DIR" --timeout 600

# 4. Write a new adversarial counterexample and verify it FAILS on current HEAD before patching
python3 "$RSI" promote-cut "$RUN_DIR" \
  --path packages/core/src/parser/escape.rsi-cut.test.ts \
  --cmd "pnpm --filter @app/core exec vitest run src/parser/escape.rsi-cut.test.ts" \
  --expect-fail

# 5. Propose, edit inside $WT, verify (full logs saved to rounds/01-*.log), apply
python3 "$RSI" propose "$RUN_DIR" --round 1 --hypothesis "Fix shell escape bypass" --pred-gain 1.0 --max-files 2 --max-loc 80
python3 "$RSI" verify "$RUN_DIR" --round 1 --timeout 600 --json
python3 "$RSI" apply-decision "$RUN_DIR" --round 1

# 6. Record independent Tier 4 review, generate PR evidence table, and clean up after human merge
python3 "$RSI" record-review "$RUN_DIR" --status approved --reviewer super-code-review --notes "No blocking findings"
python3 "$RSI" report "$RUN_DIR" --pr-markdown
python3 "$RSI" cleanup "$RUN_DIR" --keep-branch main --keep-logs
```

---

## Tier 4 Review, Safe Merge & Worktree Cleanup

Super RSI never merges automatically into your working branch. Once `status` reports `final_ready`:

1. **Generate the evidence packet & drift check**:
   ```bash
   python3 "$RSI" report "$RUN_DIR" --pr-markdown
   ```
2. **Run Tier 4 independent review** (e.g. `super-code-review`) over `git -C "$REPO" diff <base_sha>..rsi/<run-id>/<winning-branch>` and persist it via `record-review --status approved|rejected|degraded`.
3. **Merge or cherry-pick into your target branch** only after explicit human approval:
   ```bash
   git -C "$REPO" merge --no-ff rsi/<run-id>/<winning-branch>
   ```
4. **Clean up isolated worktrees and temporary RSI branches**:
   ```bash
   python3 "$RSI" cleanup "$RUN_DIR"
   ```

---

## Troubleshooting Common Gate Rejections

| Error Code | Root Cause | Fix |
|---|---|---|
| `immutable_eval_tampered` | A frozen test/bench file was edited, removed, or a new file was dropped inside a frozen directory. | Never edit frozen paths; put new adversarial tests in a separate file and lock via `promote-cut`. |
| `noisy_baseline` | `CV > max_cv` during `baseline`. | Increase work per bench run to 100–500 ms, pin inputs/seeds, increase `--warmup`, close heavy background processes. |
| `insufficient_ci_gain` | 95% Bootstrap CI lower bound `< min_ci_gain` (default `0.03`). | Gain is within noise or too small; profile again and target a larger hotspot instead of lowering thresholds. |
| `trust_region_rejected` | `rho_t = actual_gain / pred_gain < eta1`. | Your hypothesis overestimated impact; revise your mental model of the bottleneck before proposing the next round. |
| `proximal_barrier_failed` | Structural diff size penalty exceeded actual gain (common on bloated `pivot` rewrites). | Simplify the diff, switch to a surgical `narrow` patch, or pick a higher-leverage optimization. |
| `change_budget_exceeded` | Non-`pivot` edit touched more files or lines than promised in `propose`. | Keep the edit surgical, or explicitly justify a `pivot` proposal with a higher expected gain. |
