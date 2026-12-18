from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rsi_loop.py"
DEMO = ROOT / "examples" / "demo.py"


def run_rsi(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], text=True, capture_output=True, check=False)


class SuperRsiV3CommunityTest(unittest.TestCase):
    def test_doctor_detects_python_and_pnpm_monorepo_stacks(self) -> None:
        # Check self repository (Python + pyproject.toml)
        self_doc = run_rsi("doctor", str(ROOT), "--json")
        self.assertEqual(self_doc.returncode, 0, self_doc.stderr)
        data = json.loads(self_doc.stdout)
        self.assertTrue(data["ready"])
        self.assertIn("python", data["stack"]["detected_stacks"])
        self.assertTrue(data["recommended_commands"])

        # Check synthetic pnpm monorepo detection
        with tempfile.TemporaryDirectory() as tmp:
            mono = Path(tmp) / "acme-mono"
            mono.mkdir()
            subprocess.run(["git", "init", "-b", "main"], cwd=str(mono), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Dev"], cwd=str(mono), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=str(mono), check=True, capture_output=True)
            (mono / "pnpm-workspace.yaml").write_text("packages:\n  - 'packages/*'\n", encoding="utf-8")
            (mono / "package.json").write_text('{"name": "acme-mono"}\n', encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(mono), check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(mono), check=True, capture_output=True)

            mono_doc = run_rsi("doctor", str(mono), "--json")
            self.assertEqual(mono_doc.returncode, 0, mono_doc.stderr)
            mdata = json.loads(mono_doc.stdout)
            self.assertTrue(mdata["stack"]["is_monorepo"])
            self.assertIn("pnpm-monorepo", mdata["stack"]["detected_stacks"])
            self.assertTrue(any("--run-root" in c for c in mdata["recommended_commands"]))

    def test_live_4_act_demo_and_pr_markdown_report(self) -> None:
        proc = subprocess.run([sys.executable, str(DEMO)], text=True, capture_output=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("immutable_eval_tampered", proc.stdout)
        self.assertIn("active_separating_cut", proc.stdout)
        self.assertIn("Decision : ACCEPT", proc.stdout)
        self.assertIn("### Verification Evidence", proc.stdout)
        self.assertIn("Verified with [Super RSI]", proc.stdout)

    def test_distribution_manifests_are_valid(self) -> None:
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["name"], "super-rsi")
        self.assertEqual(market["plugins"][0]["name"], "super-rsi")
        pyproject_txt = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('super-rsi = "rsi_loop:main"', pyproject_txt)


if __name__ == "__main__":
    unittest.main()
