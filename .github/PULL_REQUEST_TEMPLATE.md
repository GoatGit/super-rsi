## Summary

Describe the change and why it is needed.

## Verification Evidence

Paste output from `python3 scripts/rsi_loop.py report <run-dir> --pr-markdown` (or manual test output):

```bash
python3 -m py_compile scripts/rsi_loop.py examples/demo.py
python3 -m unittest discover -s tests -v
python3 examples/demo.py
```

## Checklist

- [ ] Zero third-party dependencies added to `scripts/rsi_loop.py`
- [ ] Python 3.9+ AST compatibility preserved
- [ ] Regression tests added for new behavior or bug fixes
- [ ] `SKILL.md` and docs updated if CLI flags or gates changed
