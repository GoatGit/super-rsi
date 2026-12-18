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


def run_rsi(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


def git_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "Local Dev",
            "GIT_AUTHOR_EMAIL": "dev@example.com",
            "GIT_COMMITTER_NAME": "Local Dev",
            "GIT_COMMITTER_EMAIL": "dev@example.com",
        }
    )
    return env


def init_repo(repo: Path, *, set_git_config: bool = True) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    if set_git_config:
        subprocess.run(["git", "config", "user.name", "Real Developer"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "real@example.com"], cwd=str(repo), check=True, capture_output=True)
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "import sys; sys.path.insert(0, 'src'); import calc; assert calc.add(1, 2) == 3\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=str(repo), env=git_env(), check=True, capture_output=True)


class SuperRsiV2RegressionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "mono-repo"
        init_repo(self.repo)

    def test_heal_blocks_green_baseline_without_repro_cmd(self) -> None:
        init_d = json.loads(
            run_rsi("init", str(self.repo), "--mode", "heal", "--run-id", "green-heal", "--target", "fix").stdout
        )
        rdir, wt = Path(init_d["run_dir"]), Path(init_d["worktree"])
        self.assertTrue(init_d["git_info_exclude_updated"])
        # .super-rsi/ must not pollute git status or create .gitignore
        self.assertFalse((self.repo / ".gitignore").exists())
        st = subprocess.run(["git", "status", "--porcelain"], cwd=str(self.repo), text=True, capture_output=True, check=True)
        self.assertEqual(st.stdout.strip(), "")

        run_rsi("freeze-eval", str(rdir), "--immutable", "tests", "--test-cmd", f"{sys.executable} tests/test_calc.py")
        base = json.loads(run_rsi("baseline", str(rdir)).stdout)
        self.assertTrue(base["test"]["passed"])
        self.assertFalse(base["has_failing_signal"])
        self.assertTrue(any("baseline_already_green" in w for w in base["warnings"]))

        run_rsi("propose", str(rdir), "--round", "1", "--hypothesis", "noop comment", "--pred-gain", "1.0")
        (wt / "src" / "calc.py").write_text("def add(a, b):\n    # noop\n    return a + b\n", encoding="utf-8")
        ver = run_rsi("verify", str(rdir), "--round", "1", "--json")
        self.assertEqual(ver.returncode, 1)
        gate = json.loads(ver.stdout)
        self.assertEqual(gate["lexicographic_gate"]["first_blocking_tier"], "tier_2_trust_region")
        self.assertTrue(any("no_failing_baseline" in e for e in gate["errors"]["tier_2"]))

    def test_harden_multi_round_expect_fail_and_applied_round_immutability(self) -> None:
        init_d = json.loads(
            run_rsi("init", str(self.repo), "--mode", "harden", "--run-id", "harden-multi", "--target", "harden").stdout
        )
        rdir, wt = Path(init_d["run_dir"]), Path(init_d["worktree"])
        run_rsi("freeze-eval", str(rdir), "--immutable", "tests", "--test-cmd", f"{sys.executable} tests/test_calc.py")
        base = json.loads(run_rsi("baseline", str(rdir)).stdout)
        self.assertTrue(base["test"]["passed"])

        # Passing cut must be rejected by --expect-fail
        (wt / "tests" / "test_fake_cut.py").write_text("assert True\n", encoding="utf-8")
        bad_cut = run_rsi(
            "promote-cut", str(rdir), "--path", "tests/test_fake_cut.py", "--cmd", f"{sys.executable} tests/test_fake_cut.py", "--expect-fail"
        )
        self.assertNotEqual(bad_cut.returncode, 0)
        (wt / "tests" / "test_fake_cut.py").unlink()

        # Round 1: inject real failing cut -> fix -> accept -> final_ready
        (wt / "tests" / "test_cut1.py").write_text(
            "import sys; sys.path.insert(0, 'src'); import calc; assert calc.add('a', 'b') == 'ab'\n"
            "assert getattr(calc, 'sub', None) is not None and calc.sub(5, 2) == 3\n",
            encoding="utf-8",
        )
        p1 = run_rsi(
            "promote-cut", str(rdir), "--path", "tests/test_cut1.py", "--cmd", f"{sys.executable} tests/test_cut1.py", "--expect-fail"
        )
        self.assertEqual(p1.returncode, 0, p1.stderr)
        run_rsi("propose", str(rdir), "--round", "1", "--hypothesis", "add sub", "--pred-gain", "1.0")
        (wt / "src" / "calc.py").write_text(
            "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n",
            encoding="utf-8",
        )
        v1 = run_rsi("verify", str(rdir), "--round", "1", "--json")
        self.assertEqual(v1.returncode, 0, v1.stdout + v1.stderr)
        a1 = run_rsi("apply-decision", str(rdir), "--round", "1")
        self.assertEqual(a1.returncode, 0, a1.stderr)
        s1 = json.loads(run_rsi("status", str(rdir), "--json").stdout)
        self.assertEqual(s1["three_exit"]["exit"], "final_ready")

        # Verify real git config author was preserved (not overwritten with super-rsi@local)
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_AUTHOR") and not k.startswith("GIT_COMMITTER")}
        author = subprocess.run(
            ["git", "log", "-1", "--format=%an <%ae>"], cwd=str(wt), text=True, capture_output=True, check=True, env=clean_env
        ).stdout.strip()
        self.assertEqual(author, "Real Developer <real@example.com>")

        # Immutability guard: re-running verify/propose/apply-decision on applied round 1 must fail!
        re_ver = run_rsi("verify", str(rdir), "--round", "1", "--json")
        self.assertNotEqual(re_ver.returncode, 0)
        self.assertIn("already been applied", re_ver.stderr)
        re_prop = run_rsi("propose", str(rdir), "--round", "1", "--hypothesis", "overwrite", "--pred-gain", "1.0")
        self.assertNotEqual(re_prop.returncode, 0)
        re_app = run_rsi("apply-decision", str(rdir), "--round", "1")
        self.assertNotEqual(re_app.returncode, 0)
        # Ensure 01-gate.json remained intact with accept
        g1 = json.loads((rdir / "rounds" / "01-gate.json").read_text(encoding="utf-8"))
        self.assertEqual(g1["decision"], "accept")

        # Round 2: promote a 2nd red cut -> status flips back to continue until fixed!
        (wt / "tests" / "test_cut2.py").write_text(
            "import sys; sys.path.insert(0, 'src'); import calc; assert calc.mul(3, 4) == 12\n",
            encoding="utf-8",
        )
        p2 = run_rsi(
            "promote-cut", str(rdir), "--path", "tests/test_cut2.py", "--cmd", f"{sys.executable} tests/test_cut2.py", "--expect-fail"
        )
        self.assertEqual(p2.returncode, 0, p2.stderr)
        s_mid = json.loads(run_rsi("status", str(rdir), "--json").stdout)
        self.assertEqual(s_mid["three_exit"]["exit"], "continue")

        run_rsi("propose", str(rdir), "--round", "2", "--hypothesis", "add mul", "--pred-gain", "1.0")
        (wt / "src" / "calc.py").write_text(
            "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n\ndef mul(a, b):\n    return a * b\n",
            encoding="utf-8",
        )
        v2 = run_rsi("verify", str(rdir), "--round", "2", "--json")
        self.assertEqual(v2.returncode, 0, v2.stdout + v2.stderr)
        run_rsi("apply-decision", str(rdir), "--round", "2")
        s2 = json.loads(run_rsi("status", str(rdir), "--json").stdout)
        self.assertEqual(s2["three_exit"]["exit"], "final_ready")
        self.assertEqual(s2["promoted_cuts_count"], 2)

    def test_monorepo_run_root_setup_build_logs_node_modules_review_report_and_cleanup(self) -> None:
        # Leave an uncommitted dirty file in primary repo to test dirty-repo warning
        (self.repo / "UNCOMMITTED.txt").write_text("dirty\n", encoding="utf-8")
        ext_root = Path(self.tmp.name) / "external-rsi-runs"
        init_res = run_rsi(
            "init",
            str(self.repo),
            "--mode",
            "harden",
            "--run-id",
            "mono-ext",
            "--target",
            "Monorepo hardening",
            "--run-root",
            str(ext_root),
            "--setup-cmd",
            f"{sys.executable} -c \"from pathlib import Path; Path('.setup_done').write_text('ok')\"",
        )
        self.assertEqual(init_res.returncode, 0, init_res.stderr)
        init_d = json.loads(init_res.stdout)
        rdir, wt = Path(init_d["run_dir"]), Path(init_d["worktree"])
        self.assertTrue(str(rdir).startswith(str(ext_root.resolve())))
        self.assertTrue((wt / ".setup_done").exists())
        self.assertTrue(any("primary_worktree_dirty" in w for w in init_d["warnings"]))
        # Remove untracked marker before diff checks
        (wt / ".setup_done").unlink()

        # Freeze tests, then add build-cmd without re-passing --immutable (must preserve hashes!)
        f1 = run_rsi("freeze-eval", str(rdir), "--immutable", "tests", "--test-cmd", f"{sys.executable} tests/test_calc.py")
        self.assertEqual(f1.returncode, 0, f1.stderr)
        f2 = run_rsi(
            "freeze-eval",
            str(rdir),
            "--build-cmd",
            f"{sys.executable} -c \"import py_compile; py_compile.compile('src/calc.py', doraise=True)\"",
        )
        self.assertEqual(f2.returncode, 0, f2.stderr)
        self.assertGreater(json.loads(f2.stdout)["frozen_file_count"], 0)

        # node_modules and dist inside frozen dir must be ignored by hash verification
        (wt / "tests" / "node_modules" / "pkg").mkdir(parents=True)
        (wt / "tests" / "node_modules" / "pkg" / "index.js").write_text("module.exports = 1;\n", encoding="utf-8")
        (wt / "tests" / "dist").mkdir()
        (wt / "tests" / "dist" / "out.js").write_text("console.log(1);\n", encoding="utf-8")

        run_rsi("baseline", str(rdir))
        (wt / "tests" / "test_edge.py").write_text(
            "import sys; sys.path.insert(0, 'src'); import calc; assert calc.add(0, 0) == 0 and getattr(calc, 'OK', False)\n",
            encoding="utf-8",
        )
        run_rsi("promote-cut", str(rdir), "--path", "tests/test_edge.py", "--cmd", f"{sys.executable} tests/test_edge.py", "--expect-fail")

        # Round 1: syntax error fails build_cmd separately with full log saved
        run_rsi("propose", str(rdir), "--round", "1", "--hypothesis", "broken syntax", "--pred-gain", "1.0")
        (wt / "src" / "calc.py").write_text("def add(a, b)\n    return a + b\n", encoding="utf-8")
        v1 = run_rsi("verify", str(rdir), "--round", "1", "--json")
        self.assertEqual(v1.returncode, 1)
        g1 = json.loads(v1.stdout)
        self.assertTrue(any("build_failed" in e for e in g1["errors"]["tier_1"]))
        self.assertTrue(Path(g1["build_result"]["log"]).exists())
        run_rsi("apply-decision", str(rdir), "--round", "1")

        # Round 2: valid fix + binary file untracked check
        run_rsi("propose", str(rdir), "--round", "2", "--hypothesis", "set OK flag", "--pred-gain", "1.0")
        (wt / "src" / "calc.py").write_text("OK = True\ndef add(a, b):\n    return a + b\n", encoding="utf-8")
        v2 = run_rsi("verify", str(rdir), "--round", "2", "--json")
        self.assertEqual(v2.returncode, 0, v2.stdout + v2.stderr)
        g2 = json.loads(v2.stdout)
        self.assertTrue(Path(g2["test_result"]["log"]).exists())
        run_rsi("apply-decision", str(rdir), "--round", "2")

        # Advance primary repo HEAD by 1 commit to test drift detection in report
        (self.repo / "OTHER.md").write_text("main moved\n", encoding="utf-8")
        subprocess.run(["git", "add", "OTHER.md"], cwd=str(self.repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "main advanced"], cwd=str(self.repo), env=git_env(), check=True, capture_output=True)

        # Degraded Tier 4 review MUST remain a merge blocker
        run_rsi("record-review", str(rdir), "--status", "degraded", "--reviewer", "self", "--notes", "subagent timed out")
        rep_deg = json.loads(run_rsi("report", str(rdir), "--json").stdout)
        self.assertFalse(rep_deg["ready_for_human_merge_approval"])
        self.assertTrue(rep_deg["primary_repo_status"]["drifted_from_base"])
        self.assertEqual(rep_deg["primary_repo_status"]["commits_ahead_of_base"], 1)
        self.assertTrue(any("tier_4_review_incomplete" in b for b in rep_deg["merge_blockers"]))
        self.assertTrue(any("primary_branch_drifted" in b for b in rep_deg["merge_blockers"]))

        # Independent approved review clears Tier 4 blocker
        run_rsi("record-review", str(rdir), "--status", "approved", "--reviewer", "super-code-review", "--notes", "LGTM")
        rep_ok = json.loads(run_rsi("report", str(rdir), "--json").stdout)
        self.assertFalse(any("tier_4_review_incomplete" in b for b in rep_ok["merge_blockers"]))

        # Cleanup removes worktrees and temporary git branch cleanly
        clean_res = run_rsi("cleanup", str(rdir), "--keep-logs")
        self.assertEqual(clean_res.returncode, 0, clean_res.stderr)
        clean_d = json.loads(clean_res.stdout)
        self.assertFalse(wt.exists())
        self.assertTrue((rdir / "state.json").exists())
        self.assertIn("rsi/mono-ext/main", clean_d["deleted_branches"])


if __name__ == "__main__":
    unittest.main()
