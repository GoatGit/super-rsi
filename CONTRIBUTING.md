# Contributing

## English

Thank you for improving Super RSI. Keep changes small, verifiable, and free of third-party runtime dependencies.

Before opening a pull request:

1. Run `python3 -m py_compile scripts/rsi_loop.py tests/test_rsi_loop.py`.
2. Run `python3 -m unittest discover -s tests -v`.
3. Keep Python 3.9+ standard-library-only compatibility (no third-party packages, no 3.10+ runtime syntax such as `match/case` or `isinstance(x, A | B)`).
4. If you change CLI flags or gate rules, update `SKILL.md`, `references/gate-model.md`, `README.md`, `README.zh-CN.md`, and `docs/TUTORIAL*.md` in the same PR.
5. Record notable user-facing changes in `CHANGELOG.md`.

## 中文

感谢改进 Super RSI。请保持变更小而清晰、可验证，并坚持零第三方运行时依赖。

提交 PR 前：

1. 运行 `python3 -m py_compile scripts/rsi_loop.py tests/test_rsi_loop.py`。
2. 运行 `python3 -m unittest discover -s tests -v`。
3. 保持 Python 3.9+ 纯标准库兼容（禁止引入第三方依赖或 Python 3.10+ 运行时语法如 `match/case`、`isinstance(x, A | B)`）。
4. 若修改了 CLI 参数或门控规则，请同步更新 `SKILL.md`、`references/gate-model.md`、`README.md`、`README.zh-CN.md` 与 `docs/TUTORIAL*.md`。
5. 在 `CHANGELOG.md` 中记录面向用户的重要变更。
