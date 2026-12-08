"""Platform gate helpers (plan F2-13a; stdlib unittest): the secret scan and the commit range check used by CI.

Fake credentials are assembled from parts, so this file does not trip the scan itself.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


scan = load("secret_scan")
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


class SecretScan(unittest.TestCase):
    def rules(self, text: str) -> list[str]:
        return [rule for _, rule in scan.scan_text(text)]

    def test_finds_credential_shapes(self):
        cases = {
            "private key block": "-----BEGIN " + "RSA PRIVATE KEY-----",
            "AWS access key id": "key = " + "AKIA" + "ABCDEFGHIJKLMNOP",
            "GitHub token": "token: " + "ghp_" + "a" * 36,
            "Anthropic API key": "ANTHROPIC_API_KEY=" + "sk-ant-" + "x" * 30,
            "password in URL": "postgresql://app:" + "s3cr3tValue" + "@db.internal.example:5432/x",
        }
        for rule, text in cases.items():
            with self.subTest(rule=rule):
                self.assertIn(rule, self.rules(text))

    def test_documented_placeholders_and_allow_marker_pass(self):
        self.assertEqual(self.rules("EV_DB_URL=postgresql://user:password@localhost:5432/ev_intelligence"), [])
        self.assertEqual(self.rules("postgresql://postgres:local@127.0.0.1:5433/evi"), [])
        self.assertEqual(self.rules("AKIA" + "ABCDEFGHIJKLMNOP  # secret-scan: allow"), [])
        self.assertEqual(self.rules("https://openchargealliance.org/download/abc/"), [])

    def test_repository_is_clean(self):
        result = subprocess.run([sys.executable, str(ROOT / "scripts" / "secret_scan.py")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)


class CommitRange(unittest.TestCase):
    def test_range_reports_each_bad_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                return subprocess.run(["git", *args], cwd=tmp, env=ENV, capture_output=True, text=True, check=True).stdout
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "chore: start")
            git("commit", "-q", "--allow-empty", "-m", "feat(ocpi): add a module")
            git("commit", "-q", "--allow-empty", "-m", "Bad message.")
            script = str(ROOT / "scripts" / "check_commit_message.py")
            ok = subprocess.run([sys.executable, script, "--range", "HEAD~2..HEAD~1"], cwd=tmp, env=ENV,
                                capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            bad = subprocess.run([sys.executable, script, "--range", "HEAD~2..HEAD"], cwd=tmp, env=ENV,
                                 capture_output=True, text=True)
            self.assertEqual(bad.returncode, 1)
            self.assertIn("Bad message", bad.stderr)


class Workflows(unittest.TestCase):
    """The CI described in docs/RELEASING.md and the platform gate exist and run the gates."""

    def read(self, name: str) -> str:
        path = WORKFLOWS / name
        self.assertTrue(path.exists(), f".github/workflows/{name} is missing")
        return path.read_text(encoding="utf-8")

    def test_checks_runs_every_gate(self):
        text = self.read("checks.yml")
        for needle in ("scripts/check_commit_message.py --range", "tools/skill_check.py", "scripts/secret_scan.py",
                       "evplatform.db.migrate", "evplatform.db.importer --verify", "evplatform.db.inventory",
                       "EV_DB_URL", "postgres"):
            self.assertIn(needle, text)

    def test_pr_title_is_checked(self):
        self.assertIn("scripts/check_commit_message.py", self.read("pr-title.yml"))

    def test_freshness_review_runs_monthly_read_only(self):
        import yaml
        text = self.read("freshness.yml")
        doc = yaml.safe_load(text)
        triggers = doc.get("on", doc.get(True))                # YAML 1.1 reads the key `on` as true
        self.assertIn("schedule", triggers)
        self.assertIn("workflow_dispatch", triggers)
        cron = triggers["schedule"][0]["cron"].split()
        self.assertEqual((cron[2], cron[3]), ("1", "*"))         # once a month
        self.assertEqual(doc["permissions"], {"contents": "read"})
        self.assertIn("tools/freshness_review.py", text)
        self.assertNotIn("--fail-on-stale", text)                # stale entries do not fail the job

    def test_untrusted_pr_text_is_not_interpolated_into_scripts(self):
        for path in WORKFLOWS.glob("*.yml"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("run: ${{ github.event.pull_request.title", text, path.name)
            for line in text.split("\n"):
                if "github.event.pull_request.title" in line or "github.event.head_commit.message" in line:
                    self.assertNotIn("run:", line, f"{path.name}: pass untrusted text through env, not into run")


if __name__ == "__main__":
    unittest.main()
