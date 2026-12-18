from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rsi_loop.py"


def run_rsi(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], text=True, capture_output=True, check=False)


def init_perf_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=str(repo), check=True, capture_output=True)
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "bench").mkdir()
    (repo / "src" / "engine.py").write_text("STAGE = 0\n", encoding="utf-8")
    (repo / "tests" / "test_engine.py").write_text(
        "import sys; sys.path.insert(0, 'src'); import engine; assert engine.STAGE >= 0\n",
        encoding="utf-8",
    )
    # Deterministic staged latency ladder (read source directly to avoid same-second .pyc mtime caching):
    # STAGE 0 -> 100ms, STAGE 1 -> 40ms, STAGE 15 (regression!) -> 50ms, STAGE 2 -> 20ms, STAGE 3/4 -> 20ms (saturated)
    (repo / "bench" / "run.py").write_text(
        "from pathlib import Path\n"
        "ns = {}\n"
        "exec((Path(__file__).resolve().parents[1] / 'src' / 'engine.py').read_text(encoding='utf-8'), ns)\n"
        "table = {0: 100.0, 1: 40.0, 15: 50.0, 2: 20.0, 3: 20.0, 4: 20.0}\n"
        "print(f'latency_ms={table[ns[\"STAGE\"]]:.4f}')\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=str(repo), check=True, capture_output=True)


class SuperRsiV4MultiRoundTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "multi-repo"
        init_perf_repo(self.repo)

    def test_rolling_frontier_blocks_round2_regression_and_converges_on_saturation(self) -> None:
        init_d = json.loads(
            run_rsi(
                "init",
                str(self.repo),
                "--mode",
                "perf",
                "--run-id",
                "rolling-sat",
                "--target",
                "Peel latency bottlenecks until saturated",
                "--target-gain",
                "0.30",
                "--until-saturated",
                "--max-null-steps",
                "2",
            ).stdout
        )
        rdir, wt = Path(init_d["run_dir"]), Path(init_d["worktree"])
        run_rsi(
            "freeze-eval",
            str(rdir),
            "--immutable",
            "tests",
            "bench",
            "--test-cmd",
            f"{sys.executable} tests/test_engine.py",
            "--bench-cmd",
            f"{sys.executable} bench/run.py",
            "--metric-regex",
            r"latency_ms=([0-9.]+)",
        )
        run_rsi("baseline", str(rdir), "--runs", "5", "--warmup", "0")

        # Round 1: 100ms -> 40ms (60% step & cumulative gain, beats target_gain=0.30)
        run_rsi("propose", str(rdir), "--round", "1", "--hypothesis", "Layer 1 opt", "--pred-gain", "0.50")
        (wt / "src" / "engine.py").write_text("STAGE = 1\n", encoding="utf-8")
        v1 = run_rsi("verify", str(rdir), "--round", "1", "--runs", "5", "--warmup", "0", "--json")
        self.assertEqual(v1.returncode, 0, v1.stdout + v1.stderr)
        g1 = json.loads(v1.stdout)
        self.assertAlmostEqual(g1["step_gain"], 0.6, places=4)
        self.assertAlmostEqual(g1["cumulative_gain"], 0.6, places=4)
        run_rsi("apply-decision", str(rdir), "--round", "1")

        # Because --until-saturated is set, Round 1 must stay CONTINUE (not stop early!)
        s1 = json.loads(run_rsi("status", str(rdir), "--json").stdout)
        self.assertEqual(s1["three_exit"]["exit"], "continue")

        # Round 2: Regression vs Round 1 (40ms -> 50ms, still 50% faster than Round 0 100ms!)
        # Rolling frontier gate MUST reject this regression!
        run_rsi("propose", str(rdir), "--round", "2", "--hypothesis", "Bad layer 2 regresses to 50ms", "--pred-gain", "0.20")
        (wt / "src" / "engine.py").write_text("STAGE = 15\n", encoding="utf-8")
        v2 = run_rsi("verify", str(rdir), "--round", "2", "--runs", "5", "--warmup", "0", "--json")
        self.assertEqual(v2.returncode, 1)
        g2 = json.loads(v2.stdout)
        self.assertTrue(any("insufficient_step_ci_gain" in e for e in g2["errors"]["tier_2"]))
        run_rsi("apply-decision", str(rdir), "--round", "2")
        # Rolled back cleanly to STAGE = 1 (40ms)
        self.assertIn("STAGE = 1", (wt / "src" / "engine.py").read_text(encoding="utf-8"))

        # Round 3: Genuine Layer 2 speedup (40ms -> 20ms: step_gain=0.50, cumulative_gain=0.80)
        run_rsi("propose", str(rdir), "--round", "3", "--hypothesis", "Layer 2 opt to 20ms", "--pred-gain", "0.40")
        (wt / "src" / "engine.py").write_text("STAGE = 2\n", encoding="utf-8")
        v3 = run_rsi("verify", str(rdir), "--round", "3", "--runs", "5", "--warmup", "0", "--json")
        self.assertEqual(v3.returncode, 0, v3.stdout + v3.stderr)
        g3 = json.loads(v3.stdout)
        self.assertAlmostEqual(g3["step_gain"], 0.5, places=4)
        self.assertAlmostEqual(g3["cumulative_gain"], 0.8, places=4)
        run_rsi("apply-decision", str(rdir), "--round", "3")
        self.assertEqual(json.loads(run_rsi("status", str(rdir), "--json").stdout)["three_exit"]["exit"], "continue")

        # Rounds 4 & 5: No further speedup (20ms -> 20ms) -> hits max_null_steps=2 -> SATURATED final_ready!
        for r, stage in ((4, 3), (5, 4)):
            run_rsi("propose", str(rdir), "--round", str(r), "--hypothesis", f"Try layer {r}", "--pred-gain", "0.20")
            (wt / "src" / "engine.py").write_text(f"STAGE = {stage}\n", encoding="utf-8")
            vr = run_rsi("verify", str(rdir), "--round", str(r), "--runs", "5", "--warmup", "0", "--json")
            self.assertEqual(vr.returncode, 1)
            run_rsi("apply-decision", str(rdir), "--round", str(r))

        s_final = json.loads(run_rsi("status", str(rdir), "--json").stdout)
        self.assertEqual(s_final["three_exit"]["exit"], "final_ready")
        self.assertEqual(s_final["three_exit"]["convergence_kind"], "saturated")
        self.assertAlmostEqual(s_final["three_exit"]["best_gain"], 0.8, places=4)

        # Report PR markdown displays cumulative CI (80%) and accepted rounds (2)
        pr_md = run_rsi("report", str(rdir), "--pr-markdown").stdout
        self.assertIn("`2` accepted", pr_md)
        self.assertIn("saturated", pr_md)
        self.assertIn("80.00%", pr_md)

    def test_harden_min_rounds_and_max_rounds_controls(self) -> None:
        init_d = json.loads(
            run_rsi(
                "init",
                str(self.repo),
                "--mode",
                "harden",
                "--run-id",
                "harden-min2",
                "--target",
                "Harden at least 2 independent invariants",
                "--min-rounds",
                "2",
                "--max-rounds",
                "2",
                "--until-saturated",
            ).stdout
        )
        rdir, wt = Path(init_d["run_dir"]), Path(init_d["worktree"])
        run_rsi("freeze-eval", str(rdir), "--immutable", "tests", "--test-cmd", f"{sys.executable} tests/test_engine.py")
        run_rsi("baseline", str(rdir))

        # Round 1: Cut #1 -> fix -> accepted_rounds=1 < min_rounds=2 -> MUST stay continue!
        (wt / "tests" / "test_cut1.py").write_text(
            "import sys; sys.path.insert(0, 'src'); import engine; assert getattr(engine, 'INV1', False)\n",
            encoding="utf-8",
        )
        run_rsi("promote-cut", str(rdir), "--path", "tests/test_cut1.py", "--cmd", f"{sys.executable} tests/test_cut1.py", "--expect-fail")
        run_rsi("propose", str(rdir), "--round", "1", "--hypothesis", "Satisfy INV1", "--pred-gain", "1.0")
        (wt / "src" / "engine.py").write_text("STAGE = 0\nINV1 = True\n", encoding="utf-8")
        self.assertEqual(run_rsi("verify", str(rdir), "--round", "1", "--json").returncode, 0)
        run_rsi("apply-decision", str(rdir), "--round", "1")
        s1 = json.loads(run_rsi("status", str(rdir), "--json").stdout)
        self.assertEqual(s1["three_exit"]["exit"], "continue")

        # Round 2: Cut #2 -> fix -> accepted_rounds=2 reaches max_rounds=2 -> final_ready (max_rounds_reached)!
        (wt / "tests" / "test_cut2.py").write_text(
            "import sys; sys.path.insert(0, 'src'); import engine; assert getattr(engine, 'INV2', False)\n",
            encoding="utf-8",
        )
        run_rsi("promote-cut", str(rdir), "--path", "tests/test_cut2.py", "--cmd", f"{sys.executable} tests/test_cut2.py", "--expect-fail")
        run_rsi("propose", str(rdir), "--round", "2", "--hypothesis", "Satisfy INV2", "--pred-gain", "1.0")
        (wt / "src" / "engine.py").write_text("STAGE = 0\nINV1 = True\nINV2 = True\n", encoding="utf-8")
        self.assertEqual(run_rsi("verify", str(rdir), "--round", "2", "--json").returncode, 0)
        run_rsi("apply-decision", str(rdir), "--round", "2")
        s2 = json.loads(run_rsi("status", str(rdir), "--json").stdout)
        self.assertEqual(s2["three_exit"]["exit"], "final_ready")
        self.assertEqual(s2["three_exit"]["convergence_kind"], "max_rounds_reached")


if __name__ == "__main__":
    unittest.main()
