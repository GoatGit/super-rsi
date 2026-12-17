# super-rsi

A bounded, verification-gated Recursive Self-Improvement (RSI) skill for coding agents. It turns codebase self-healing and performance optimization into a disciplined constrained-optimization loop with isolated git worktrees, an immutable evaluation harness, adversarial counterexample generation, trust-region rollback, and four-tier lexicographic acceptance gates.

The method transfers the anti-sycophancy decision-optimization paper [`如何拒绝AI谄媚人类.md`](https://github.com/GoatGit/super-survey) into verifiable software engineering—alongside [`super-survey`](https://github.com/GoatGit/super-survey) (research & decision optimization) and [`super-code-review`](https://github.com/GoatGit/super-code-review) (adversarial read-only code review).

## Install

```bash
npx skills add GoatGit/super-rsi
```

Install globally (all projects):

```bash
npx skills add GoatGit/super-rsi -g
```

Or copy this repository into your agent's skills directory:

```bash
git clone https://github.com/GoatGit/super-rsi.git ~/.agents/skills/super-rsi
```

## Use

Ask the agent to iteratively self-heal failing/flaky behavior or optimize performance against measurable benchmarks. The loop runs a fixed non-commutative sequence inside an isolated git worktree:

```text
freeze constraints & eval (Π_C) -> baseline profile (M_E) -> multi-strategy proposal (G)
  -> edit worktree -> adversarial counterexamples (A) -> exogenous verify & gate (S)
  -> commit or null-step rollback & three-exit stop (V)
```

Core CLI workflow:

```bash
python3 scripts/rsi_loop.py init /path/to/repo --mode perf --target "Cut parser P99 by 30%"
python3 scripts/rsi_loop.py freeze-eval <run-dir> --immutable tests/ bench/ --test-cmd "pytest" --bench-cmd "python3 bench/run.py"
python3 scripts/rsi_loop.py baseline <run-dir> --runs 7 --warmup 2
python3 scripts/rsi_loop.py propose <run-dir> --round 1 --branch main --hypothesis "Index lookup by key" --pred-gain 0.25 --max-files 2 --max-loc 80 --move-type narrow
python3 scripts/rsi_loop.py verify <run-dir> --round 1 --branch main --runs 7 --warmup 2
python3 scripts/rsi_loop.py apply-decision <run-dir> --round 1
python3 scripts/rsi_loop.py status <run-dir> --json
```

What the exogenous gate enforces:

- **Tier 1 (Hard Constraints `F(C)`)**: SHA-256 tamper check on frozen tests/benchmarks, passing test suite, differential equivalence check, promoted adversarial counterexamples, and change-radius budget.
- **Tier 2 (Trust-Region Gain `rho_t`)**: `k/k` deterministic bug-repro fix (`heal`) and/or multi-run Bootstrap 95% CI lower bound meeting `min_ci_gain` with `rho_t = actual_gain / pred_gain >= eta1` (`perf`/`joint`).
- **Tier 3 (Proximal Anti-Chattering)**: verified gain must clear a complexity penalty proportional to structural distance; large `pivot` refactors face a higher barrier than surgical `keep`/`narrow` edits.
- **Tier 4 (Independent Review)**: winning branch diff undergoes adversarial review before merging to the user's primary branch.

Rejected rounds execute a hard **null-step rollback** (`git reset --hard`), contract the trust-region radius, record the failure signature, and escalate after consecutive null steps.

## Layout

```text
SKILL.md                        workflow, bilevel boundary, hard rules
agents/openai.yaml              UI metadata (display_name: "Super RSI")
references/gate-model.md        four-tier lexicographic gate, Bootstrap CI, proximal barrier
references/adversarial-probes.md primal column generation and dual cutting-plane probes
references/failure-modes.md     10 reward-hacking and pseudo-evolution failure modes
scripts/rsi_loop.py             zero-dependency exogenous RSI loop & gate CLI
tests/                          unit and end-to-end git worktree tests
```

## Requirements

Python 3.9+ with the standard library only, plus `git`. No third-party packages or network access are required.

## License

MIT
# super-rsi
