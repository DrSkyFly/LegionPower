"""Use real pipes and an unprivileged test process, never sudo or pkexec."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from legion_power import client, cli, core, demo


_TEST_PROCESS = r"""
import sys
from pathlib import Path
action, log = sys.argv[1:]
if action == 'denied':
    print('sudo: пароль нужен', flush=True)
    sys.exit(1)
if action == 'cancel':
    sys.exit(126)
if action == 'noagent':
    sys.exit(127)
if action == 'warning':
    print('sudo: example warning', flush=True)
print('legion-power/1 ready', flush=True)
line = sys.stdin.buffer.readline(4097)
with Path(log).open('ab') as stream:
    stream.write(line)
if action == 'failed':
    print('firmware refused', flush=True)
    sys.exit(1)
if action == 'interrupted':
    sys.exit(126)
"""


class AuthorizationTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "dispatch.log"
        self.commands = []
        self.actions = []
        self.request = {"operation": "auth-check"}
        self.real_popen = subprocess.Popen

    def process(self, argv, **kwargs):
        self.commands.append(argv)
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["stdin"], subprocess.PIPE)
        action = self.actions.pop(0)
        if action == "missing":
            raise FileNotFoundError
        return self.real_popen([sys.executable, "-IB", "-c", _TEST_PROCESS, action, str(self.log)], **kwargs)

    def send(self, *actions, uid=1000):
        self.actions = list(actions)
        with patch.object(client, "system_helper", return_value=str(client.HELPER)), \
                patch.object(client.os, "geteuid", return_value=uid), \
                patch.object(client.subprocess, "Popen", side_effect=self.process):
            return client.send(self.request)

    def assert_once(self):
        self.assertEqual([json.loads(line) for line in self.log.read_bytes().splitlines()], [self.request])
        for argv in self.commands:
            self.assertNotIn("auth-check", str(argv))
            self.assertEqual(argv[-2:], [str(client.HELPER), "--request"])
        self.assertFalse(self.actions)

    def test_sudo_without_terminal_or_prompt(self):
        self.assertEqual(self.send("ok"), "sudo")
        self.assertEqual(self.commands[0][:3], ["/usr/bin/sudo", "-n", "--"])
        self.assert_once()

    def test_sudo_warning_before_ready(self):
        self.assertEqual(self.send("warning"), "sudo")
        self.assert_once()

    def test_denial_falls_back_to_graphical_agent(self):
        self.assertEqual(self.send("denied", "ok"), "Polkit")
        self.assertEqual(self.commands[1][:2], ["/usr/bin/pkexec", "--disable-internal-agent"])
        self.assert_once()

    def test_no_sudo_uses_polkit(self):
        self.assertEqual(self.send("missing", "ok"), "Polkit")
        self.assert_once()

    def test_cancel_no_agent_and_no_pkexec(self):
        for result, msg in (("cancel", "отменена"), ("noagent", "Polkit"), ("missing", "pkexec")):
            with self.subTest(result=result), self.assertRaisesRegex(core.PowerError, msg):
                self.send("denied", result)
            self.assertFalse(self.log.exists())

    def test_no_retry_after_helper_reported_an_error(self):
        with self.assertRaisesRegex(core.PowerError, "firmware refused"):
            self.send("failed")
        self.assertEqual(len(self.commands), 1)
        self.assert_once()

    def test_no_retry_even_when_child_dies_after_dispatch(self):
        with self.assertRaisesRegex(core.PowerError, "прервана"):
            self.send("interrupted")
        self.assertEqual(len(self.commands), 1)
        self.assert_once()

    def test_already_root_uses_no_privilege_provider(self):
        self.assertEqual(self.send("ok", uid=0), "root")
        self.assertEqual(len(self.commands[0]), 2)
        self.assert_once()

    def test_demo_cannot_dispatch(self):
        self.request = client.request(demo.sample("amd-8"), "profile", "balanced")
        with self.assertRaises(core.PowerError):
            self.send("ok")
        self.assertFalse(self.commands)

    def test_reject_user_writable_and_linked_helpers(self):
        candidate = self.log.with_name("test-helper")
        candidate.write_bytes(core.READY)
        candidate.chmod(0o777)
        link = self.log.with_name("link")
        link.symlink_to(candidate)
        for path in (candidate, link):
            with patch.object(client, "HELPER", path), self.assertRaises(core.PowerError):
                client.system_helper()
        self.assertFalse(self.log.exists())

    def test_auth_check_does_not_read_or_write_firmware_or_lock(self):
        line = json.dumps(self.request).encode() + b"\n"
        out = io.BytesIO()
        with patch.object(core.os, "geteuid", return_value=0), \
                patch.object(core.sys, "argv", ["core.py", "--request"]), \
                patch.object(core.sys, "stdin") as stdin, patch.object(core.sys, "stdout") as stdout, \
                patch.object(core, "Hardware", side_effect=AssertionError("hardware")), \
                patch.object(core.os, "open", side_effect=AssertionError("lock")):
            stdin.buffer, stdout.buffer = io.BytesIO(line), out
            self.assertEqual(core.helper(), 0)
        self.assertEqual(out.getvalue(), core.READY)
        with patch.object(cli, "Hardware", side_effect=AssertionError("hardware")), \
                patch.object(client, "send", return_value="sudo") as sender, patch.object(sys, "stdout", io.StringIO()):
            self.assertEqual(cli.run(cli.parser().parse_args(["auth-check"])), 0)
            sender.assert_called_once_with(self.request)

    def test_helper_rejects_bad_or_incomplete_channel(self):
        for argv, data in ((["core.py", "arbitrary"], b"{}\n"), (["core.py", "--request"], b"{}"),
                           (["core.py", "--request"], b"x" * core.MAX_REQUEST + b"\n")):
            with patch.object(core.os, "geteuid", return_value=0), patch.object(sys, "argv", argv), \
                    patch.object(sys, "stdin") as stdin, patch.object(sys, "stdout") as stdout, \
                    patch.object(sys, "stderr", io.StringIO()), patch.object(os, "open", side_effect=AssertionError("lock")):
                stdin.buffer, stdout.buffer = io.BytesIO(data), io.BytesIO()
                self.assertEqual(core.helper(), 1)
