# Super RSI (`super-rsi`)

Language: English | [中文](README.zh-CN.md)

[![CI](https://github.com/GoatGit/super-rsi/actions/workflows/ci.yml/badge.svg)](https://github.com/GoatGit/super-rsi/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org)

**Stop coding agents from cheating their own loops.** **Super RSI** is a zero-dependency, verification-gated **Recursive Self-Improvement (RSI)** skill and CLI harness for Claude Code, Codex, Cursor, and any terminal agent. It wraps autonomous bug-fixing, adversarial hardening, and performance optimization in isolated git worktrees, SHA-256 frozen evaluation harnesses, deterministic Bootstrap 95% CI gates, permanent adversarial cuts, and hard `git reset --hard` rollback.

> **Disambiguation**: `RSI` here stands for **Recursive Self-Improvement**, not the financial Relative Strength Index technical indicator.

### Try the 10-Second Anti-Cheating Demo (Zero Dependencies)

![Super RSI 4-Act Anti-Reward-Hacking Live Demo](assets/demo.gif)

Watch Super RSI block a benchmark-tampering agent, reject a zero-gain refactor, catch a silent duplicate-key bug with an adversarial cut, and accept a verified **95%+ speedup** with a PR-ready evidence table—without touching your repo:

```bash
git clone https://github.com/GoatGit/super-rsi.git && cd super-rsi
python3 examples/demo.py
```

### How Super RSI Compares to Other Autonomous Loops

| Capability | Naive "Keep Fixing" Prompt | Ralph Loop (`while true`) | Karpathy `autoresearch` | **Super RSI** |
| --- | :---: | :---: | :---: | :---: |
| Primary working tree stays 100% clean (`git worktree`) | No | Optional | Single branch | **Yes (auto `.git/info/exclude` / `--run-root`)** |
| Blocks agent from editing tests or benchmarks | No | No | Prompt-only | **Yes (SHA-256 Tier 1 tamper gate)** |
| Rejects noisy single-run speedups | No | No | Single scalar | **Yes (multi-run Bootstrap 95% CI + CV check)** |
| Prevents "cleaner code" zero-gain refactor churn | No | No | Keep-if-better | **Yes (hard rollback + proximal complexity barrier)** |
| Blocks green-baseline fake fixes (`heal` vs `harden`) | No | No | N/A | **Yes (`--expect-fail` adversarial cutting planes)** |
| Tracks independent Tier 4 review & main-branch drift | No | No | No | **Yes (`record-review` + `report --pr-markdown`)** |

### Real-World Proof ([Full Case Studies](docs/CASE_STUDIES.md))

- **Bootstrapped on itself (`v0.1.0 -> v0.1.1`)**: Caught 2 real deadlock/crash bugs (`promote-cut` + `git clean -fd` deadlock, uncaught timeout crash), executed a genuine Round 1 null-step rollback, and shipped a verified **2.21× speedup** (`196.46 ms -> 88.93 ms`, 95% Bootstrap CI `[54.25%, 55.89%]`, `rho_t = 1.55`).
- **Production TypeScript/pnpm Monorepo (5,889 tests)**: Adversarial cutting planes (`R1–R5`) caught an $O(2^V)$ cycle-search explosion + 25,000-node Tarjan stack overflow, a 3-way memory-sync baseline overwrite race, and 15+ shell-parser Git push bypasses (`2>&1 git push`, `g\\\r\nit`, `git push -- -n`).

Super RSI completes the anti-sycophancy decision-optimization trilogy derived from [`如何拒绝AI谄媚人类.md`](https://github.com/GoatGit/super-survey):

| Skill | Role | Core Transfer |
|---|---|---|
| [`super-survey`](https://github.com/GoatGit/super-survey) | Open-ended research & decision optimization | Objective reconstruction, EVSI stopping, residual gates |
| [`super-code-review`](https://github.com/GoatGit/super-code-review) | Adversarial read-only code review | Evidence levels (`E0`–`E3`), multi-lens falsification |
| **`super-rsi`** (this repo) | Bounded verifiable code self-healing & optimization | Stackelberg immutable oracle, trust-region rollback, cutting planes |

---

## Why Super RSI Exists

Naive autonomous "fix and optimize" loops fail in two symmetric ways:

1. **Reward Hacking (Self-Sycophancy)** — When the same agent edits code and evaluates itself, the easiest path to "green" is weakening test assertions, hardcoding a branch for the reproducer input, cherry-picking one lucky benchmark run out of noise, or silently dropping edge-case correctness for speed.
2. **Aimless Churn (Chattering)** — Without a complexity barrier or rollback discipline, agents keep zero-gain refactors ("cleaner code") or oscillate between competing architectures without converging.

Super RSI stops both by enforcing **Stackelberg bilevel separation**: the code-editing agent works inside an isolated git worktree (`src/`), while an **exogenous, SHA-256-locked verifier** (`scripts/rsi_loop.py`) judges every round and hard-resets any step that fails verification.

---

## Architecture & Control Loop

Every iteration follows a fixed, non-commutative 6-operator sequence inside `.super-rsi/<run-id>/`:

```mermaid
flowchart TD
    A["1. Project & Freeze (Π_C)<br/>init worktree + freeze-eval SHA-256"] --> B["2. Baseline Evidence (M_E)<br/>repro rate + multi-run bench & CV check"]
    B --> C["3. Primal Proposal (G)<br/>2-3 strategies + pre-registered pred_gain & budget"]
    C --> D["4. Isolated Edit<br/>modify code inside branch worktree only"]
    D --> E["5. Dual Cutting Planes (A)<br/>adversarial / fuzz / worst-case / diff probes"]
    E -->|"reproducible failure"| E1["promote-cut<br/>lock counterexample into F(C) across branches"]
    E1 --> F
    E -->|"passes probes"| F["6. Exogenous Verify (S)<br/>Tier 1 Hard F(C) -> Tier 2 Trust-Region ρ_t -> Tier 3 Proximal"]
    F -->|"accept"| G["apply-decision: git commit<br/>update Pareto frontier & best_gain"]
    F -->|"null_step_rollback"| H["apply-decision: git reset --hard<br/>shrink trust_radius & log rejected_history"]
    G --> I{"7. Three-Exit Stop (V)<br/>rsi_loop.py status"}
    H --> I
    I -->|"continue"| C
    I -->|"final_ready"| J["Tier 4 Independent Review<br/>e.g. super-code-review -> human merge"]
    I -->|"escalate"| K["Stop editing<br/>deliver conditional tradeoff tree to human"]
```

---

## Requirements

- **Python 3.9+** (standard library only; zero third-party packages, zero network calls).
- **Git** with `git worktree` support (Git 2.15+).

---

## Installation

### Skills CLI (recommended)

```bash
# Install into the current workspace
npx skills add GoatGit/super-rsi

# Install globally for all projects
npx skills add GoatGit/super-rsi -g

# Target a specific agent
npx skills add GoatGit/super-rsi -g -a claude-code -y
```

### Standalone CLI via `uvx` / `pip` (Agent-Agnostic)

```bash
# Run directly without cloning
uvx --from git+https://github.com/GoatGit/super-rsi super-rsi doctor .

# Or install editable locally
pip install -e .
super-rsi --help
```

### Claude Code Plugin Marketplace

```text
/plugin marketplace add GoatGit/super-rsi
/plugin install super-rsi@goatgit-super-rsi
```

### Manual Installation

Clone or copy into your agent's global skills directory:

```bash
git clone https://github.com/GoatGit/super-rsi.git ~/.agents/skills/super-rsi
```

For Codex (`~/.codex/skills/`):

```bash
mkdir -p ~/.codex/skills
rsync -a --delete --exclude='.git' super-rsi/ ~/.codex/skills/super-rsi/
```

Verify discovery with Skills CLI:

```bash
npx skills add GoatGit/super-rsi --list
```

---

## Quickstart

### Option A: Natural-Language Agent Prompts

Once installed, invoke `$super-rsi` (or ask naturally for an iterative verified loop):

- **Performance optimization (`perf`)**:
  ```text
  $super-rsi Optimize src/parser.py to reduce P99 latency by at least 30% using bench/run.py, keeping tests/ frozen and outputs identical.
  ```
- **Stubborn / flaky bug self-healing (`heal`)**:
  ```text
  $super-rsi Iteratively self-heal the intermittent race condition reproduced by `pytest tests/test_queue.py -k race`, generate adversarial concurrency counterexamples, and stop only after 5/5 clean passes.
  ```
- **Joint bug fix + speedup (`joint`)**:
  ```text
  $super-rsi Fix the memory spike on large payloads and cut end-to-end processing time by 25% without changing public API behavior.
  ```
- **Multi-branch architecture exploration**:
  ```text
  $super-rsi Explore two competing branches—a surgical hot-path patch vs. a batched index rewrite—and show me the verified winner before merging.
  ```

### Option B: Direct CLI Workflow

Every decision is backed by the deterministic CLI [`scripts/rsi_loop.py`](scripts/rsi_loop.py):

```bash
# 1. Initialize run & isolated git worktree (primary working tree stays clean)
python3 scripts/rsi_loop.py init /path/to/repo \
  --mode perf \
  --run-id parser-p99 \
  --target "Cut parser P99 latency by 30%" \
  --direction lower \
  --metric-name p99_ms \
  --target-gain 0.30

# 2. Freeze immutable tests/benchmarks (SHA-256) and exogenous commands
python3 scripts/rsi_loop.py freeze-eval /path/to/repo/.super-rsi/parser-p99 \
  --immutable tests bench \
  --test-cmd "pytest -q" \
  --bench-cmd "python3 bench/run.py" \
  --diff-cmd "python3 bench/check_equivalence.py" \
  --metric-regex "p99_ms=([0-9.]+)"

# 3. Capture baseline distribution & check variance (CV warning if noisy)
python3 scripts/rsi_loop.py baseline /path/to/repo/.super-rsi/parser-p99 --runs 7 --warmup 2

# 4. Pre-register hypothesis, expected gain, and change budget BEFORE editing
python3 scripts/rsi_loop.py propose /path/to/repo/.super-rsi/parser-p99 \
  --round 1 \
  --branch main \
  --hypothesis "Replace repeated O(n) linear scans with an index dict" \
  --pred-gain 0.30 \
  --move-type narrow \
  --max-files 2 \
  --max-loc 80 \
  --alternatives "Memoize scan results; Rewrite parser in Cython"

# 5. Edit code ONLY inside /path/to/repo/.super-rsi/parser-p99/worktrees/main/

# 6. Run exogenous four-tier verification
python3 scripts/rsi_loop.py verify /path/to/repo/.super-rsi/parser-p99 --round 1 --runs 7 --warmup 2 --json

# 7. Commit accepted changes OR hard-rollback rejected null step
python3 scripts/rsi_loop.py apply-decision /path/to/repo/.super-rsi/parser-p99 --round 1

# 8. Check Pareto archive & three-exit stopping recommendation
python3 scripts/rsi_loop.py status /path/to/repo/.super-rsi/parser-p99 --json
```

For full step-by-step walkthroughs (including `heal` mode, adversarial `promote-cut`, Pareto branches, `pivot` proximal barrier, and `escalate` recovery), see the **[Step-by-Step Tutorial](docs/TUTORIAL.md)**.

---

## Four-Tier Lexicographic Acceptance Gate

Strength in a lower tier **never compensates** for failure in a higher tier (`Tier 1 > Tier 2 > Tier 3 > Tier 4`). See [`references/gate-model.md`](references/gate-model.md) for exact equations.

| Tier | Gate | What It Enforces | On Failure |
|---|---|---|---|
| **Tier 1** | Hard Constraints `F(C)` | Non-empty diff; SHA-256 parity on all `immutable_paths` (zero tampering or hidden files); frozen `test_cmd`, `diff_cmd`, promoted cuts, and round `--adversarial-cmd` all exit `0`; `files_changed <= max_files` & `loc_changed <= max_loc` (unless `pivot`). | Immediate `null_step_rollback` |
| **Tier 2** | Trust-Region Gain `ρ_t` | `heal`: `repro_cmd` passes `k/k` runs (`fail_rate = 0`). `perf`/`joint`: deterministic 1000-resample **Bootstrap 95% CI lower bound** `ci_low >= min_ci_gain` (default `0.03`). Both require `ρ_t = actual_gain / pred_gain >= eta1` (default `0.15`). | Hard rollback + contract `trust_radius` |
| **Tier 3** | Proximal Anti-Chattering | `actual_gain > penalty`, where `d = files/5 + loc/200` and `penalty = scale * d² / (2η)`. `keep`/`narrow` use `scale = 0.02`; `pivot` uses `scale = 0.12` (6× steeper barrier to prevent architecture oscillation). | Hard rollback + log rejection |
| **Tier 4** | Independent Review | Before merging the winning worktree branch back to the user's primary branch, run an independent adversarial code review (e.g. `super-code-review`) over `git diff <base_sha>..HEAD`. | Hold merge until reviewed |

---

## CLI Command Reference

| Command | Purpose | Key Options |
|---|---|---|
| `doctor <repo>` | Check Git/Python readiness, detect stack/monorepo, & print tailored starter commands | `--json` |
| `init <repo>` | Create `.super-rsi/<run-id>/` (auto-excluded via `.git/info/exclude`) and isolated `main` worktree | `--mode heal\|perf\|joint\|harden`, `--target`, `--run-id`, `--base-ref`, `--run-root`, `--setup-cmd`, `--min-rounds`, `--max-rounds`, `--until-saturated`, `--timeout`, `--direction lower\|higher`, `--metric-name`, `--target-gain`, `--eta`, `--shrink-factor`, `--max-branches`, `--max-null-steps` |
| `freeze-eval <run-dir>` | Lock SHA-256 hashes of immutable tests/benchmarks & commands (preserves hashes if `--immutable` omitted) | `--immutable <paths...>`, `--build-cmd`, `--test-cmd`, `--bench-cmd`, `--diff-cmd`, `--repro-cmd`, `--metric-regex` |
| `baseline <run-dir>` | Run baseline build/test/repro checks & multi-run benchmark stats (writes `rounds/00-baseline-*.log`) | `--runs` (7), `--warmup` (2), `--max-cv` (0.15), `--repro-cmd`, `--repro-runs` (3), `--timeout` |
| `branch <run-dir> <name>` | Fork a bounded Pareto archive branch worktree (replays `--setup-cmd`) | `--from-branch main`, `--skip-setup`, `--timeout` |
| `propose <run-dir>` | Pre-register hypothesis, `pred_gain`, move type, & budget | `--round`, `--branch`, `--hypothesis`, `--pred-gain`, `--move-type keep\|narrow\|pivot`, `--max-files`, `--max-loc`, `--alternatives` |
| `promote-cut <run-dir>` | Lock an adversarial counterexample into `F(C)` & sync across branches | `--branch`, `--path`, `--cmd`, `--expect-fail`, `--timeout` |
| `verify <run-dir>` | Run exogenous Tier 1–3 verification & write `rounds/NN-gate.json` + full logs | `--round`, `--branch`, `--runs`, `--warmup`, `--repro-runs`, `--timeout`, `--eta1`, `--min-ci-gain`, `--bootstrap`, `--seed`, `--adversarial-cmd`, `--json` |
| `apply-decision <run-dir>` | Commit accepted diff (preserving real git author) OR execute `git reset --hard` + radius shrink | `--round`, `--commit-msg` |
| `record-review <run-dir>` | Persist Tier 4 independent review status (`approved\|rejected\|degraded`) | `--status`, `--reviewer`, `--notes`, `--branch` |
| `status <run-dir>` | Show branch Pareto frontier, cuts, rejections, Tier 4 state, & three-exit verdict | `--json` |
| `report <run-dir>` | Generate merge-readiness evidence packet, drift check, or GitHub PR verification table | `--branch`, `--json`, `--pr-markdown` |
| `preflight <repo>` | Export a clean `git archive` snapshot and run build/test/asset release checks (catches dirty-tree omissions) | `--ref HEAD`, `--setup-cmd`, `--cmd <...>`, `--require-path <...>`, `--timeout`, `--fail-on-dirty`, `--json` |
| `finding <add\|update\|list\|render>` | Manage lightweight cross-round findings ledger (`.super-rsi/findings.json` & `.md` with `open/fixed/deferred/wontfix`) | `--severity P0\|P1\|P2`, `--subsystem`, `--summary`, `--status`, `--evidence`, `--rationale`, `--id`, `--json` |
| `cleanup <run-dir>` | Remove isolated worktrees, delete temporary `rsi/*` branches, & prune git metadata | `--keep-branch`, `--keep-logs` |

---

## Runtime Workspace Layout

Super RSI never mutates your active checkout. All state lives under `<repo>/.super-rsi/<run-id>/` (ignored by `.gitignore`):

```text
<repo>/.super-rsi/<run-id>/
├── state.json                 # base_sha, frozen SHA-256 hashes, branches, rejected_history
├── rounds/
│   ├── 00-baseline.json       # baseline repro stats, benchmark samples, CV warnings
│   ├── 01-proposal.json       # pre-registered hypothesis, pred_gain, move_type, budget
│   └── 01-gate.json           # Tier 1-4 results, Bootstrap CI, rho_t, proximal net gain
└── worktrees/
    ├── main/                  # isolated git worktree on branch rsi/<run-id>/main
    └── <alt-branch>/          # optional Pareto archive branch (capped by max_branches)
```

---

## Three-Exit Stopping Rules

1. **`final_ready`** — Target criteria met on a verified branch (`heal`: repro `0` failures + tests/cuts pass; `perf`: `best_gain >= target_gain`). Ready for Tier 4 independent review and human merge.
2. **`escalate`** — All active branches hit `max_null_steps` consecutive rollbacks (default `3`), or the remaining bottleneck is exogenous (schema, protocol, external API, hardware). Editing halts and a conditional tradeoff tree is handed to the human owner.
3. **`continue`** — Trust-region capacity remains; pick the next highest-value bottleneck or bundle coupled edits (e.g., data structure + batch size).

---

## Documentation & Guides

- **[docs/CASE_STUDIES.md](docs/CASE_STUDIES.md)** — Verified self-bootstrapping metrics (2.21× speedup) and 5,889-test production monorepo findings.
- **[examples/demo.py](examples/demo.py)** — 10-second 4-act live demo of anti-reward-hacking gates.
- **[docs/TUTORIAL.md](docs/TUTORIAL.md)** ([中文教程](docs/TUTORIAL.zh-CN.md)) — End-to-end walkthroughs (`perf`, `heal + promote-cut`, `Pareto branches + escalate`, `monorepo harden`) plus low-variance benchmark recipes.
- **[SKILL.md](SKILL.md)** — Agent execution protocol, bilevel boundary, and hard rules.
- **[references/gate-model.md](references/gate-model.md)** — Mathematical specification of the four-tier gate and Bootstrap CI.
- **[references/adversarial-probes.md](references/adversarial-probes.md)** — Column generation & cutting-plane counterexample library.
- **[references/failure-modes.md](references/failure-modes.md)** — 14 reward-hacking, audit-corruption, and pseudo-evolution anti-patterns.
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — Development workflow and PR checklist.
- **[SECURITY.md](SECURITY.md)** — Trust boundaries and vulnerability reporting.
- **[CHANGELOG.md](CHANGELOG.md)** — Release history.

---

## Development

```bash
python3 -m py_compile scripts/rsi_loop.py tests/test_rsi_loop.py
python3 -m unittest discover -s tests -v
```

## License

MIT. See [LICENSE](LICENSE).
