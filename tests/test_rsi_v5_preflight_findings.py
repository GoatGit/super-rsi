from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rsi_loop.py"


def run_rsi(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], text=True, capture_output=True, check=False)


def init_basic_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=str(repo), check=True, capture_output=True)
    (repo / "src").mkdir()
    (repo / "src" / "main.py").write_text("import helper\nprint(helper.VALUE)\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/main.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial commit missing helper"], cwd=str(repo), check=True, capture_output=True)


class SuperRsiV5PreflightAndFindingsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "app-repo"
        init_basic_repo(self.repo)

    def test_preflight_catches_uncommitted_dependency_and_missing_release_asset(self) -> None:
        # Untracked local helper makes local run pass, simulating the classic Release CI trap
        (self.repo / "src" / "helper.py").write_text("VALUE = 42\n", encoding="utf-8")
        local_ok = subprocess.run([sys.executable, "src/main.py"], cwd=str(self.repo), text=True, capture_output=True, check=False)
        self.assertEqual(local_ok.returncode, 0)

        # Preflight runs inside a clean git archive HEAD -> MUST catch both missing helper.py and missing whats-new asset!
        pre_fail = run_rsi(
            "preflight",
            str(self.repo),
            "--require-path",
            "src/whats-new/2.0.0.json",
            "--cmd",
            f"{sys.executable} src/main.py",
            "--json",
        )
        self.assertEqual(pre_fail.returncode, 1)
        data = json.loads(pre_fail.stdout)
        self.assertFalse(data["passed"])
        self.assertIn("src/helper.py", data["untracked_files"])
        self.assertIn("src/whats-new/2.0.0.json", data["missing_required_paths"])
        self.assertTrue(any("preflight_cmd_failed" in e for e in data["errors"]))

        # Commit both helper.py and whats-new/2.0.0.json -> preflight MUST pass cleanly!
        (self.repo / "src" / "whats-new").mkdir(parents=True)
        (self.repo / "src" / "whats-new" / "2.0.0.json").write_text('{"version": "2.0.0"}\n', encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=str(self.repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "add helper and release notes"], cwd=str(self.repo), check=True, capture_output=True)

        pre_ok = run_rsi(
            "preflight",
            str(self.repo),
            "--require-path",
            "src/whats-new/2.0.0.json",
            "--cmd",
            f"{sys.executable} src/main.py",
            "--fail-on-dirty",
            "--json",
        )
        self.assertEqual(pre_ok.returncode, 0, pre_ok.stdout + pre_ok.stderr)
        ok_data = json.loads(pre_ok.stdout)
        self.assertTrue(ok_data["passed"])
        self.assertEqual(ok_data["missing_required_paths"], [])

        # Dirty untracked file with --fail-on-dirty must fail
        (self.repo / "LEFTOVER.tmp").write_text("oops\n", encoding="utf-8")
        pre_dirty = run_rsi("preflight", str(self.repo), "--fail-on-dirty", "--json")
        self.assertEqual(pre_dirty.returncode, 1)
        self.assertTrue(any("primary_worktree_dirty" in e for e in json.loads(pre_dirty.stdout)["errors"]))

    def test_findings_ledger_lifecycle_and_markdown_rendering(self) -> None:
        # Add P0 open finding + P2 wontfix product decision
        r1 = run_rsi(
            "finding",
            "add",
            str(self.repo),
            "--severity",
            "P0",
            "--subsystem",
            "macos-ui",
            "--summary",
            "NSOpenPanel called from background thread",
            "--evidence",
            "src/dialog.rs:42",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        f1 = json.loads(r1.stdout)["finding"]
        self.assertEqual(f1["id"], "F-001")
        self.assertEqual(f1["status"], "open")

        # .super-rsi/ must be auto-excluded via .git/info/exclude without polluting git status
        st = subprocess.run(["git", "status", "--porcelain"], cwd=str(self.repo), text=True, capture_output=True, check=True)
        self.assertEqual(st.stdout.strip(), "")

        r2 = run_rsi(
            "finding",
            "add",
            str(self.repo),
            "--severity",
            "P2",
            "--subsystem",
            "sidebar",
            "--summary",
            "Remove Rules sidebar entry",
            "--status",
            "wontfix",
            "--rationale",
            "Product direction simplified navigation; intentionally removed",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(json.loads(r2.stdout)["finding"]["id"], "F-002")

        # Filter open findings -> only F-001
        ls_open = json.loads(run_rsi("finding", "list", str(self.repo), "--status", "open", "--json").stdout)
        self.assertEqual(ls_open["count"], 1)
        self.assertEqual(ls_open["findings"][0]["id"], "F-001")

        # Mark F-001 fixed
        upd = run_rsi(
            "finding",
            "update",
            str(self.repo),
            "--id",
            "F-001",
            "--status",
            "fixed",
            "--evidence",
            "dispatched to main queue + regression test added",
        )
        self.assertEqual(upd.returncode, 0, upd.stderr)
        self.assertEqual(json.loads(upd.stdout)["finding"]["status"], "fixed")

        # Verify rendered findings.md contains structured sections and rationale
        md_path = self.repo / ".super-rsi" / "findings.md"
        self.assertTrue(md_path.exists())
        md_text = md_path.read_text(encoding="utf-8")
        self.assertIn("open=0", md_text)
        self.assertIn("fixed=1", md_text)
        self.assertIn("wontfix=1", md_text)
        self.assertIn("NSOpenPanel called from background thread", md_text)
        self.assertIn("Product direction simplified navigation", md_text)


if __name__ == "__main__":
    unittest.main()
