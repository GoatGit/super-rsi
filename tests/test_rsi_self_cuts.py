from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rsi_loop.py"


def load_mod():
    spec = importlib.util.spec_from_file_location("rsi_loop_cuts", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_rsi(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], text=True, capture_output=True, check=False)


def git_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
    )
    return env


class SuperRsiSelfCutRegressionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "r"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-b", "main"], cwd=str(self.repo), check=True, capture_output=True)
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "src" / "m.py").write_text("X = 1\n", encoding="utf-8")
        (self.repo / "tests" / "t.py").write_text(
            "import sys; sys.path.insert(0, 'src'); import m; assert m.X == 1\n", encoding="utf-8"
        )
        subprocess.run(["git", "add", "."], cwd=str(self.repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=str(self.repo), env=git_env(), check=True, capture_output=True)

    def test_promoted_cut_survives_consecutive_null_step_rollbacks_without_committing_dirty_src(self) -> None:
        init_d = json.loads(
            run_rsi("init", str(self.repo), "--mode", "heal", "--run-id", "cut-survive", "--target", "fix").stdout
        )
        rdir = Path(init_d["run_dir"])
        rwt = Path(init_d["worktree"])
        run_rsi("freeze-eval", str(rdir), "--immutable", "tests", "--test-cmd", f"{sys.executable} tests/t.py")
        run_rsi("baseline", str(rdir))

        # Dirty src/ edit present during promote-cut must remain uncommitted
        (rwt / "src" / "m.py").write_text("X = 999\n", encoding="utf-8")
        (rwt / "tests" / "test_cut.py").write_text(
            "import sys; sys.path.insert(0, 'src'); import m; assert getattr(m, 'Y', None) == 2\n",
            encoding="utf-8",
        )
        promo = run_rsi(
            "promote-cut",
            str(rdir),
            "--branch",
            "main",
            "--path",
            "tests/test_cut.py",
            "--cmd",
            f"{sys.executable} tests/test_cut.py",
            "--expect-fail",
        )
        self.assertEqual(promo.returncode, 0, promo.stderr)
        st = subprocess.run(["git", "status", "--porcelain"], cwd=str(rwt), text=True, capture_output=True, check=True)
        self.assertIn("src/m.py", st.stdout)

        # Two consecutive null-step rollbacks must preserve the promoted cut file
        for r in (1, 2):
            run_rsi("propose", str(rdir), "--round", str(r), "--hypothesis", f"bad {r}", "--pred-gain", "1.0")
            (rwt / "src" / "m.py").write_text(f"X = {r + 10}\n", encoding="utf-8")
            ver = run_rsi("verify", str(rdir), "--round", str(r), "--json")
            self.assertEqual(ver.returncode, 1)
            app = run_rsi("apply-decision", str(rdir), "--round", str(r))
            self.assertEqual(app.returncode, 0, app.stderr)
            self.assertTrue((rwt / "tests" / "test_cut.py").exists())

        # Valid Round 3 edit passes without immutable_eval_tampered deadlock
        run_rsi("propose", str(rdir), "--round", "3", "--hypothesis", "valid edit", "--pred-gain", "1.0")
        (rwt / "src" / "m.py").write_text("X = 1\nY = 2\n", encoding="utf-8")
        v3 = run_rsi("verify", str(rdir), "--round", "3", "--json")
        self.assertEqual(v3.returncode, 0, v3.stdout)

    def test_timeout_expired_returns_structured_exit_124_and_spaced_cjk_filenames(self) -> None:
        mod = load_mod()
        proc = mod.run_shell_cmd(self.repo, f"{sys.executable} -c 'import time; time.sleep(5)'", timeout=1)
        self.assertEqual(proc.returncode, 124)
        self.assertIn("timed out", proc.stderr)

        spaced = self.repo / "src" / "模块 space.py"
        spaced.write_text("A = 1\nB = 2\n", encoding="utf-8")
        stats = mod.collect_worktree_diff_stats(self.repo)
        self.assertIn("src/模块 space.py", stats["files"])
        self.assertEqual(stats["loc_changed"], 2)

    def test_bootstrap_odd_even_and_zero_baseline_invariants(self) -> None:
        mod = load_mod()
        res_odd = mod.bootstrap_relative_improvement(
            [10.0, 20.0, 30.0, 40.0, 50.0], [5.0, 10.0, 15.0, 20.0], "lower", n_boot=300, seed=1
        )
        self.assertAlmostEqual(res_odd["point_gain"], (30.0 - 12.5) / 30.0, places=5)
        res_zero = mod.bootstrap_relative_improvement([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], "lower", n_boot=200, seed=1)
        self.assertEqual(res_zero["point_gain"], 0.0)
        self.assertEqual(res_zero["ci_low"], 0.0)


if __name__ == "__main__":
    unittest.main()
