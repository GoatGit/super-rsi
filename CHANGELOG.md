# Changelog

All notable changes to Super RSI are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
