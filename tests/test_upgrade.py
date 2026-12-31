"""Exercise the upgrade branch with a fake installer and a fake laptop only."""
from pathlib import Path
import os
import subprocess
import tempfile
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]


class UpgradeTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Extract only the branch below the machine-specific preflight. There
        # are no real package manager or privilege-provider calls in the copy.
        original = (ROOT / "tools/install-and-check").read_text()
        branch = original[original.index("mkdir -p .local backups"):original.index('log="$(mktemp')]
        branch = branch.replace("/usr/bin/sudo /usr/bin/dpkg", "./test-install")
        branch = branch.replace("/usr/bin/legion-power", "./legion-power")
        self.assertNotIn("sudo", branch)
        self.assertNotIn("/usr/bin/dpkg", branch)
        self.assertNotIn("probe", branch)
        (self.root / "upgrade").write_text("set -euo pipefail\numask 077\n" + branch)
        install = self.root / "test-install"
        install.write_text('#!/bin/sh\necho "install $*" >> calls\n')
        install.chmod(0o700)
        app = self.root / "legion-power"
        app.write_text('''#!/usr/bin/python3 -I
import sys, os, json
op = sys.argv[1]
with open("calls", "a") as out:
    print(op, file=out)
if op in ("report", "status"):
    value = 65 if op == "report" else int(os.environ.get("TEST_NEW_VALUE", "65"))
    print(json.dumps({"mode": os.environ.get("TEST_MODE", "custom"), "extra_version": "0.5.0",
                      "limits": {"ctgp": {"value": value, "editable": True}}}))
elif op == "save":
    with open(sys.argv[2], "x") as out:
        print("mock", file=out)
elif op not in ("auth-check", "driver", "monitor"):
    sys.exit(1)
''')
        app.chmod(0o700)

    def upgrade(self, **env):
        return subprocess.run(["bash", "upgrade", "--upgrade"], cwd=self.root, text=True,
                              env=os.environ | env, capture_output=True, timeout=10)

    def test_custom_uses_one_backup_and_no_write(self):
        result = self.upgrade()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "calls").read_text().splitlines(), [
            "report", "save", "install -i dist/legion-power_0.8.0_all.deb dist/legion-power-extra-dkms_0.5.0_all.deb",
            "auth-check", "driver", "status", "status", "monitor"])
        self.assertEqual(len(list((self.root / "backups").glob("*.json"))), 1)

    def test_balanced_does_not_save_a_custom_backup(self):
        result = self.upgrade(TEST_MODE="balanced")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("save", (self.root / "calls").read_text())

    def test_unexpected_changes_are_reported_and_not_overwritten(self):
        result = self.upgrade(TEST_NEW_VALUE="80")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ctgp", result.stderr)
        self.assertNotIn("restore", (self.root / "calls").read_text())
