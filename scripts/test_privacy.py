"""Synthetic privacy and real Git hook tests. No account access required."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import privacy

ROOT = Path(__file__).resolve().parents[1]


class DetectionTests(unittest.TestCase):
    def test_workstations_and_personal_addresses(self):
        for sample in (b"/" + b"Users/operator/work", b"/" + b"home/operator/work",
                       b"C:\\" + br"Users\operator\work", b"person" + b"@mail.company.dev"):
            self.assertTrue(privacy.reason(b"notes.md", sample, {}))
        for sample in (b"/users/{user}/info", b"owner@example.com", b"person@demo.invalid",
                       b"123+developer@users.noreply.github.com"):
            self.assertIsNone(privacy.reason(b"notes.md", sample, {}))

    def test_credentials_and_key_material(self):
        sample_value = secrets.token_hex(16).encode()
        for name in (b"EASYDNS_API_TOKEN", b"EASYDNS_API_KEY", b"api_token", b"api_key", b"password"):
            for assignment in (name + b'="' + sample_value + b'"', b'"' + name + b'": "' + sample_value + b'"',
                               b"export " + name + b"=" + sample_value):
                self.assertTrue(privacy.reason(b"demo.tf", assignment, {}))
        for sample in (b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----", b"ghp_" + sample_value,
                       b"Authorization: " + b"Basic " + sample_value):
            self.assertTrue(privacy.reason(b"file", sample, {}))
        self.assertTrue(privacy.reason(b"main.go", b"token" + b" := `" + sample_value + b"`", {}))
        self.assertTrue(privacy.reason(b"config", b"secret" + b"=" + sample_value, {}))
        for sample in (b"api_key = var.api_key", b"api_token = local.token", b'api_key = "your-key"'):
            self.assertIsNone(privacy.reason(b"demo.tf", sample, {}))

    def test_runtime_artifacts(self):
        for name in (b"dev/terraform.tfstate.backup", b"input.auto.tfvars.json", b"plan.tfplan",
                     b"tfplan", b"root/.env.local", b"cert.pem", b"key.pfx", b".terraform/a"):
            self.assertTrue(privacy.forbidden(name))
        for sample in (b"PK\x03\x04", b'{"serial":5,"terraform_version":"1"}',
                       b'{"terraform_version":"1","planned_values":{}}'):
            self.assertTrue(privacy.reason(b"renamed", sample, {}))

    def test_fingerprints_preserve_punctuation_and_case_variants(self):
        value = secrets.token_hex(8).encode() + b":|/" + secrets.token_hex(8).encode()
        rules = {len(value): {privacy.digest(value)}}
        self.assertTrue(privacy.protected(b"prefix-" + value.upper() + b"-suffix", rules))
        self.assertFalse(privacy.protected(value[:-1], rules))
        with patch.dict(os.environ, {"EASYDNS_PRIVACY_FINGERPRINTS": "{invalid"}):
            with self.assertRaises(ValueError):
                privacy.load_rules()


class HookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name) / "repo"
        self.cwd.mkdir()
        self.env = {"HOME": tmp.name, "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
        self.run_cmd("git", "init", "-q")
        self.run_cmd("git", "config", "user.name", "Test")
        self.run_cmd("git", "config", "user.email", "user@example.invalid")
        shutil.copytree(ROOT / ".githooks", self.cwd / ".githooks")
        (self.cwd / "scripts").mkdir()
        for script in ("privacy.py", "install_hooks.sh"):
            shutil.copyfile(ROOT / "scripts" / script, self.cwd / "scripts" / script)
        self.identifier = secrets.token_hex(10).encode()
        self.run_cmd("python3", "-B", "scripts/privacy.py", "--configure", data=self.identifier)
        self.run_cmd("sh", "scripts/install_hooks.sh")

    def run_cmd(self, *args, data=b"", reject=False):
        result = subprocess.run(args, cwd=self.cwd, env=self.env, capture_output=True, input=data)
        self.assertEqual(result.returncode != 0, reject, "unexpected command outcome")
        if reject:
            self.assertIn(b"Privacy", result.stderr)
            self.assertNotIn(self.identifier, result.stderr + result.stdout)
        return result.stdout.strip()

    def test_staged_data_and_metadata(self):
        rules = self.cwd.parent / ".config/easydns-terraform/privacy-fingerprints.json"
        self.assertEqual(rules.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.identifier, rules.read_bytes())
        self.assertTrue(json.loads(rules.read_bytes()))
        note = self.cwd / "note"
        note.write_bytes(self.identifier)
        self.run_cmd("git", "add", "note")
        note.write_bytes(b"clean")
        self.run_cmd("git", "commit", "-qm", "staged leak", reject=True)
        self.run_cmd("git", "add", "note")
        self.run_cmd("git", "commit", "-qm", self.identifier.decode(), reject=True)
        self.run_cmd("git", "commit", "-qm", "clean")
        self.run_cmd("git", "mv", "note", "saved.tfplan")
        self.run_cmd("git", "commit", "-qm", "restricted rename", reject=True)

    def test_new_history(self):
        note = self.cwd / "note"
        note.write_bytes(self.identifier)
        self.run_cmd("git", "add", "note")
        self.run_cmd("git", "commit", "-qm", "hidden in history", "--no-verify")
        note.write_bytes(b"clean")
        self.run_cmd("git", "commit", "-qam", "clean")
        self.run_cmd("python3", "-B", "scripts/privacy.py", reject=True)

    def test_annotated_tags_and_reference_names(self):
        self.run_cmd("git", "commit", "--allow-empty", "-qm", "clean")
        head = self.run_cmd("git", "rev-parse", "HEAD")
        line = b"HEAD " + head + b" refs/heads/main " + b"0"*40 + b"\n"
        self.run_cmd(".githooks/pre-push", data=line)
        self.run_cmd(".githooks/pre-push", data=line.replace(b"main", self.identifier), reject=True)
        self.run_cmd("git", "tag", "-a", "demo", "-m", self.identifier.decode())
        oid = self.run_cmd("git", "rev-parse", "demo")
        line = b"refs/tags/demo " + oid + b" refs/tags/demo " + b"0"*40 + b"\n"
        self.run_cmd(".githooks/pre-push", data=line, reject=True)

    def test_ci_rules_and_personal_email(self):
        rules = self.cwd.parent / ".config/easydns-terraform/privacy-fingerprints.json"
        self.env["EASYDNS_PRIVACY_FINGERPRINTS"] = rules.read_text()
        rules.unlink()
        self.run_cmd("git", "commit", "--allow-empty", "-qm", self.identifier.decode(), reject=True)
        self.run_cmd("git", "config", "user.email", "person" + "@mail.company.dev")
        self.run_cmd("git", "commit", "--allow-empty", "-qm", "private email", reject=True)

    def test_fail_closed_when_private_rules_are_missing(self):
        rules = self.cwd.parent / ".config/easydns-terraform/privacy-fingerprints.json"
        rules.unlink()
        result = subprocess.run([".githooks/pre-commit"], cwd=self.cwd, env=self.env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"fingerprints unavailable", result.stderr)


if __name__ == "__main__":
    unittest.main()
