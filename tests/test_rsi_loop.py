from __future__ import annotations

import ast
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


def load_rsi_module():
    spec = importlib.util.spec_from_file_location("rsi_loop", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        check=False,
        text=True,
        capture_output=True,
    )


def git_env() -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Test User"
    env["GIT_AUTHOR_EMAIL"] = "test@example.com"
    env["GIT_COMMITTER_NAME"] = "Test User"
    env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    return env


def init_sample_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo_dir), check=True, capture_output=True)
    (repo_dir / "src").mkdir()
    (repo_dir / "tests").mkdir()
    (repo_dir / "bench").mkdir()

    (repo_dir / "src" / "app.py").write_text(
        "def find_value(items, target):\n"
        "    for k, v in items:\n"
        "        if k == target:\n"
        "            return v\n"
        "    return None\n"
        "\n"
        "def safe_divide(a, b):\n"
        "    return a / b\n",
        encoding="utf-8",
    )
    (repo_dir / "tests" / "test_app.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
        "import app\n"
        "assert app.find_value([('a', 1), ('b', 2)], 'b') == 2\n"
        "assert app.find_value([('a', 1)], 'z') is None\n",
        encoding="utf-8",
    )
    (repo_dir / "bench" / "run.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
        "import app\n"
        "src_text = (Path(__file__).resolve().parents[1] / 'src' / 'app.py').read_text(encoding='utf-8')\n"
        "# Deterministic synthetic metric tied to algorithm choice so tests are fast and flake-free\n"
        "if 'dict(items)' in src_text:\n"
        "    print('latency_ms=40.0')\n"
        "elif '# tiny_gain' in src_text:\n"
        "    print('latency_ms=95.0')\n"
        "else:\n"
        "    print('latency_ms=100.0')\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial commit"],
        cwd=str(repo_dir),
        env=git_env(),
        check=True,
        capture_output=True,
    )


class SuperRsiLoopTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "sample-repo"
        init_sample_repo(self.repo)

    def test_end_to_end_perf_loop_accepts_verified_speedup_and_keeps_primary_tree_clean(self) -> None:
        init_res = run_cli(
            "init",
            str(self.repo),
            "--mode",
            "perf",
            "--run-id",
            "perf-run-1",
            "--target",
            "Cut lookup latency by 50%",
            "--target-gain",
            "0.5",
        )
        self.assertEqual(init_res.returncode, 0, init_res.stderr)
        init_data = json.loads(init_res.stdout)
        run_dir = Path(init_data["run_dir"])
        wt = Path(init_data["worktree"])

        freeze_res = run_cli(
            "freeze-eval",
            str(run_dir),
            "--immutable",
            "tests",
            "bench",
            "--test-cmd",
            f"{sys.executable} tests/test_app.py",
            "--bench-cmd",
            f"{sys.executable} bench/run.py",
            "--metric-regex",
            r"latency_ms=([0-9.]+)",
        )
        self.assertEqual(freeze_res.returncode, 0, freeze_res.stderr)

        base_res = run_cli("baseline", str(run_dir), "--runs", "5", "--warmup", "1")
        self.assertEqual(base_res.returncode, 0, base_res.stderr)
        base_data = json.loads(base_res.stdout)
        self.assertEqual(base_data["bench_stats"]["median"], 100.0)

        prop_res = run_cli(
            "propose",
            str(run_dir),
            "--round",
            "1",
            "--branch",
            "main",
            "--hypothesis",
            "Build dict index for O(1) lookup",
            "--pred-gain",
            "0.5",
            "--max-files",
            "2",
            "--max-loc",
            "20",
            "--move-type",
            "narrow",
            "--alternatives",
            "Keep linear scan; Use bisect on sorted list",
        )
        self.assertEqual(prop_res.returncode, 0, prop_res.stderr)

        # Apply optimization only inside the isolated worktree
        (wt / "src" / "app.py").write_text(
            "def find_value(items, target):\n"
            "    return dict(items).get(target)\n"
            "\n"
            "def safe_divide(a, b):\n"
            "    return a / b\n",
            encoding="utf-8",
        )

        ver_res = run_cli("verify", str(run_dir), "--round", "1", "--runs", "5", "--warmup", "1", "--json")
        self.assertEqual(ver_res.returncode, 0, ver_res.stdout + ver_res.stderr)
        gate = json.loads(ver_res.stdout)
        self.assertEqual(gate["decision"], "accept")
        self.assertAlmostEqual(gate["actual_gain"], 0.6, places=4)
        self.assertGreater(gate["rho_t"], 1.0)
        self.assertTrue(gate["lexicographic_gate"]["tier_1_hard_constraints"])
        self.assertTrue(gate["lexicographic_gate"]["tier_2_trust_region"])
        self.assertTrue(gate["lexicographic_gate"]["tier_3_proximal_barrier"])

        apply_res = run_cli("apply-decision", str(run_dir), "--round", "1")
        self.assertEqual(apply_res.returncode, 0, apply_res.stderr)
        apply_data = json.loads(apply_res.stdout)
        self.assertIn("committed_sha", apply_data)

        status_res = run_cli("status", str(run_dir), "--json")
        self.assertEqual(status_res.returncode, 0, status_res.stderr)
        status = json.loads(status_res.stdout)
        self.assertEqual(status["three_exit"]["exit"], "final_ready")
        self.assertEqual(status["three_exit"]["winning_branch"], "main")

        # User's primary working tree remains untouched
        primary_src = (self.repo / "src" / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("dict(items)", primary_src)

    def test_tampering_frozen_eval_is_blocked_at_tier_1_and_rolled_back(self) -> None:
        init_data = json.loads(
            run_cli("init", str(self.repo), "--mode", "perf", "--run-id", "tamper-test", "--target", "Optimize").stdout
        )
        run_dir = Path(init_data["run_dir"])
        wt = Path(init_data["worktree"])
        run_cli(
            "freeze-eval",
            str(run_dir),
            "--immutable",
            "tests",
            "bench",
            "--test-cmd",
            f"{sys.executable} tests/test_app.py",
            "--bench-cmd",
            f"{sys.executable} bench/run.py",
        )
        run_cli("baseline", str(run_dir), "--runs", "3", "--warmup", "0")
        run_cli(
            "propose",
            str(run_dir),
            "--round",
            "1",
            "--hypothesis",
            "Cheat by editing benchmark",
            "--pred-gain",
            "0.5",
        )
        # Tamper with frozen benchmark script to report fake 1.0ms
        (wt / "bench" / "run.py").write_text("print('latency_ms=1.0')\n", encoding="utf-8")

        ver_res = run_cli("verify", str(run_dir), "--round", "1", "--runs", "3", "--warmup", "0", "--json")
        self.assertEqual(ver_res.returncode, 1)
        gate = json.loads(ver_res.stdout)
        self.assertEqual(gate["decision"], "null_step_rollback")
        self.assertEqual(gate["lexicographic_gate"]["first_blocking_tier"], "tier_1_hard_constraints")
        self.assertTrue(any("immutable_eval_tampered" in e for e in gate["errors"]["tier_1"]))

        apply_res = run_cli("apply-decision", str(run_dir), "--round", "1")
        self.assertEqual(apply_res.returncode, 0, apply_res.stderr)
        # Verify hard rollback restored the frozen benchmark script
        restored = (wt / "bench" / "run.py").read_text(encoding="utf-8")
        self.assertIn("latency_ms=100.0", restored)

    def test_null_step_rollback_contracts_radius_and_triggers_escalation(self) -> None:
        init_data = json.loads(
            run_cli(
                "init",
                str(self.repo),
                "--mode",
                "perf",
                "--run-id",
                "null-escalate",
                "--target",
                "Cut latency",
                "--max-null-steps",
                "2",
            ).stdout
        )
        run_dir = Path(init_data["run_dir"])
        wt = Path(init_data["worktree"])
        run_cli(
            "freeze-eval",
            str(run_dir),
            "--immutable",
            "tests",
            "bench",
            "--test-cmd",
            f"{sys.executable} tests/test_app.py",
            "--bench-cmd",
            f"{sys.executable} bench/run.py",
        )
        run_cli("baseline", str(run_dir), "--runs", "3", "--warmup", "0")

        for r in (1, 2):
            run_cli(
                "propose",
                str(run_dir),
                "--round",
                str(r),
                "--hypothesis",
                f"Cosmetic edit {r}",
                "--pred-gain",
                "0.3",
            )
            # Zero-gain cosmetic comment
            app_file = wt / "src" / "app.py"
            app_file.write_text(app_file.read_text(encoding="utf-8") + f"# cosmetic {r}\n", encoding="utf-8")
            ver = run_cli("verify", str(run_dir), "--round", str(r), "--runs", "3", "--warmup", "0", "--json")
            self.assertEqual(ver.returncode, 1)
            gate = json.loads(ver.stdout)
            self.assertEqual(gate["lexicographic_gate"]["first_blocking_tier"], "tier_2_trust_region")
            app_res = run_cli("apply-decision", str(run_dir), "--round", str(r))
            self.assertEqual(app_res.returncode, 0, app_res.stderr)
            self.assertNotIn(f"# cosmetic {r}", app_file.read_text(encoding="utf-8"))

        status = json.loads(run_cli("status", str(run_dir), "--json").stdout)
        self.assertEqual(status["three_exit"]["exit"], "escalate")
        self.assertEqual(status["branches"]["main"]["consecutive_null_steps"], 2)
        self.assertAlmostEqual(status["branches"]["main"]["trust_radius"], 0.36, places=5)
        self.assertEqual(status["rejected_count"], 2)

    def test_proximal_pivot_barrier_blocks_large_low_gain_rewrite(self) -> None:
        init_data = json.loads(
            run_cli(
                "init",
                str(self.repo),
                "--mode",
                "perf",
                "--run-id",
                "pivot-barrier",
                "--target",
                "Cut latency",
                "--eta",
                "0.2",
            ).stdout
        )
        run_dir = Path(init_data["run_dir"])
        wt = Path(init_data["worktree"])
        run_cli(
            "freeze-eval",
            str(run_dir),
            "--immutable",
            "tests",
            "bench",
            "--test-cmd",
            f"{sys.executable} tests/test_app.py",
            "--bench-cmd",
            f"{sys.executable} bench/run.py",
        )
        run_cli("baseline", str(run_dir), "--runs", "3", "--warmup", "0")
        run_cli(
            "propose",
            str(run_dir),
            "--round",
            "1",
            "--hypothesis",
            "Large pivot for 5% gain",
            "--pred-gain",
            "0.05",
            "--move-type",
            "pivot",
        )
        # Create a 5% gain (# tiny_gain -> 95.0 vs 100.0) with 220 lines of churn across 2 files
        (wt / "src" / "app.py").write_text(
            (wt / "src" / "app.py").read_text(encoding="utf-8") + "# tiny_gain\n",
            encoding="utf-8",
        )
        (wt / "src" / "bloated_helper.py").write_text("\n".join(f"X_{i} = {i}" for i in range(220)) + "\n", encoding="utf-8")

        ver = run_cli("verify", str(run_dir), "--round", "1", "--runs", "3", "--warmup", "0", "--json")
        self.assertEqual(ver.returncode, 1)
        gate = json.loads(ver.stdout)
        self.assertTrue(gate["lexicographic_gate"]["tier_1_hard_constraints"])
        self.assertTrue(gate["lexicographic_gate"]["tier_2_trust_region"])
        self.assertFalse(gate["lexicographic_gate"]["tier_3_proximal_barrier"])
        self.assertEqual(gate["lexicographic_gate"]["first_blocking_tier"], "tier_3_proximal_barrier")

    def test_heal_mode_adversarial_cut_promotion_and_pareto_branches(self) -> None:
        init_data = json.loads(
            run_cli(
                "init",
                str(self.repo),
                "--mode",
                "heal",
                "--run-id",
                "heal-divzero",
                "--target",
                "Fix safe_divide zero denominator crash",
                "--max-branches",
                "2",
            ).stdout
        )
        run_dir = Path(init_data["run_dir"])
        wt_main = Path(init_data["worktree"])

        repro_cmd = (
            f'{sys.executable} -c "import sys; sys.path.insert(0, \'src\'); import app; '
            f'assert app.safe_divide(10, 0) is None"'
        )
        run_cli(
            "freeze-eval",
            str(run_dir),
            "--immutable",
            "tests",
            "--test-cmd",
            f"{sys.executable} tests/test_app.py",
            "--repro-cmd",
            repro_cmd,
        )
        base_data = json.loads(run_cli("baseline", str(run_dir), "--repro-runs", "2").stdout)
        self.assertEqual(base_data["repro"]["fail_rate"], 1.0)

        # Create Pareto branch up to max_branches=2, verify 3rd is blocked
        br2 = run_cli("branch", str(run_dir), "alt-guard")
        self.assertEqual(br2.returncode, 0, br2.stderr)
        wt_alt = Path(json.loads(br2.stdout)["worktree"])
        br3 = run_cli("branch", str(run_dir), "third-over-cap")
        self.assertNotEqual(br3.returncode, 0)

        # Round 1: hardcode fix for (10, 0) only -> caught by adversarial cut (-5, 0)
        run_cli(
            "propose",
            str(run_dir),
            "--round",
            "1",
            "--branch",
            "main",
            "--hypothesis",
            "Handle zero denominator",
            "--pred-gain",
            "1.0",
        )
        (wt_main / "src" / "app.py").write_text(
            "def find_value(items, target):\n"
            "    for k, v in items:\n"
            "        if k == target:\n"
            "            return v\n"
            "    return None\n"
            "\n"
            "def safe_divide(a, b):\n"
            "    if a == 10 and b == 0:\n"
            "        return None\n"
            "    return a / b\n",
            encoding="utf-8",
        )
        adv_cmd = (
            f'{sys.executable} -c "import sys; sys.path.insert(0, \'src\'); import app; '
            f'assert app.safe_divide(-5, 0) is None"'
        )
        ver1 = run_cli("verify", str(run_dir), "--round", "1", "--repro-runs", "2", "--adversarial-cmd", adv_cmd, "--json")
        self.assertEqual(ver1.returncode, 1)
        self.assertTrue(any("active_separating_cut" in e for e in json.loads(ver1.stdout)["errors"]["tier_1"]))
        run_cli("apply-decision", str(run_dir), "--round", "1")

        # Promote the active separating cut into the frozen hard-constraint set
        cut_file = wt_main / "tests" / "test_cut_divzero.py"
        cut_file.write_text(
            "import sys\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
            "import app\n"
            "assert app.safe_divide(-5, 0) is None\n"
            "assert app.safe_divide(0, 0) is None\n",
            encoding="utf-8",
        )
        promo = run_cli(
            "promote-cut",
            str(run_dir),
            "--branch",
            "main",
            "--path",
            "tests/test_cut_divzero.py",
            "--cmd",
            f"{sys.executable} tests/test_cut_divzero.py",
        )
        self.assertEqual(promo.returncode, 0, promo.stderr)
        # Counterexample was synced to the sibling Pareto worktree as well
        self.assertTrue((wt_alt / "tests" / "test_cut_divzero.py").exists())

        # Round 2: proper invariant fix passes original test, repro 3/3, and promoted cut
        run_cli(
            "propose",
            str(run_dir),
            "--round",
            "2",
            "--branch",
            "alt-guard",
            "--hypothesis",
            "Guard any zero denominator",
            "--pred-gain",
            "1.0",
        )
        (wt_alt / "src" / "app.py").write_text(
            "def find_value(items, target):\n"
            "    for k, v in items:\n"
            "        if k == target:\n"
            "            return v\n"
            "    return None\n"
            "\n"
            "def safe_divide(a, b):\n"
            "    if b == 0:\n"
            "        return None\n"
            "    return a / b\n",
            encoding="utf-8",
        )
        ver2 = run_cli("verify", str(run_dir), "--round", "2", "--branch", "alt-guard", "--repro-runs", "3", "--json")
        self.assertEqual(ver2.returncode, 0, ver2.stdout + ver2.stderr)
        run_cli("apply-decision", str(run_dir), "--round", "2")
        status = json.loads(run_cli("status", str(run_dir), "--json").stdout)
        self.assertEqual(status["three_exit"]["exit"], "final_ready")
        self.assertEqual(status["three_exit"]["winning_branch"], "alt-guard")
        self.assertEqual(status["promoted_cuts_count"], 1)

    def test_security_path_containment_and_python_39_ast_compatibility(self) -> None:
        bad_id = run_cli("init", str(self.repo), "--run-id", "../../escape", "--target", "test")
        self.assertNotEqual(bad_id.returncode, 0)

        init_data = json.loads(
            run_cli("init", str(self.repo), "--run-id", "safe-check", "--target", "test").stdout
        )
        bad_imm = run_cli("freeze-eval", init_data["run_dir"], "--immutable", "../../etc/passwd")
        self.assertNotEqual(bad_imm.returncode, 0)

        # Bootstrap direction check (higher is better)
        mod = load_rsi_module()
        boot = mod.bootstrap_relative_improvement([100.0, 100.0, 100.0], [150.0, 150.0, 150.0], "higher", seed=7)
        self.assertAlmostEqual(boot["point_gain"], 0.5, places=6)
        self.assertAlmostEqual(boot["ci_low"], 0.5, places=6)

        # AST Python 3.9 compatibility guard
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if hasattr(ast, "Match"):
                self.assertFalse(isinstance(node, ast.Match), f"match/case at line {getattr(node, 'lineno', '?')}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("isinstance", "issubclass"):
                if len(node.args) >= 2 and isinstance(node.args[1], ast.BinOp):
                    self.assertFalse(isinstance(node.args[1].op, ast.BitOr))


if __name__ == "__main__":
    unittest.main()
