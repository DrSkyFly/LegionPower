"""Both languages must use the same reports, settings and hardware commands."""
import ast
import json
import os
from pathlib import Path
import re
import string
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from legion_power import cli, client, core, demo, i18n, monitor
from legion_power.translations import EN
from .hardware_fixture import Rig

ROOT = Path(__file__).resolve().parents[1]
CYRILLIC = re.compile("[а-яА-ЯёЁ]")


class LanguageTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.select, i18n.preference)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cfg = Path(directory.name)
        env = patch.dict(os.environ, XDG_CONFIG_HOME=str(self.cfg))
        env.start()
        self.addCleanup(env.stop)

    def test_auto_and_unsupported_locale(self):
        for env, expected in (({"LANG": "ru_RU.UTF-8"}, "ru"),
                              ({"LANGUAGE": "pl:en_GB:ru"}, "en"),
                              ({"LANGUAGE": "ru:en", "LANG": "en_US"}, "ru"),
                              ({"LANG": "de_DE", "LC_MESSAGES": "ru-RU"}, "ru"),
                              ({"LC_ALL": "en_US", "LANG": "ru_RU"}, "en"),
                              ({"LANG": "de_DE"}, "en"), ({}, "en")):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                i18n.select("auto")
                self.assertEqual(i18n.language, expected)

    def test_persistence_override_and_invalid_file(self):
        with patch.object(i18n.os, "geteuid", return_value=1000):
            os.environ.pop("LEGION_POWER_LANG", None)
            i18n.select("en", save=True)
            self.assertEqual(i18n._initial(), "en")
            path = self.cfg / "legion-power/language"
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            i18n.select("ru")
            self.assertEqual(i18n._initial(), "en")
            path.write_bytes(b"bad\xff")
            self.assertEqual(i18n._initial(), "auto")
            with self.assertRaises(ValueError):
                i18n.select("de", save=True)
            self.assertEqual(path.read_bytes(), b"bad\xff")

    def test_catalog_matches_format_fields(self):
        def fields(text):
            return sorted((key, spec, conv) for _, key, spec, conv in string.Formatter().parse(text)
                          if key is not None)
        for ru, en in EN.items():
            self.assertTrue(en.strip(), ru)
            self.assertNotRegex(en, CYRILLIC)
            self.assertEqual(fields(ru), fields(en), ru)
        for src in [*ROOT.glob("legion_power/*.py"), ROOT / "tools/check-compat"]:
            for call in ast.walk(ast.parse(src.read_text())):
                if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
                    continue
                if call.func.id == "tr" and isinstance(call.args[0], ast.Constant):
                    self.assertIn(call.args[0].value, EN, f"{src.name} line {call.lineno}")
                if call.func.id == "_text":
                    a, b = (part.value for part in call.args)
                    self.assertEqual(fields(a), fields(b), a)
                    self.assertNotRegex(b, CYRILLIC)

    def test_platforms_and_cli(self):
        i18n.select("en")
        self.assertNotRegex(cli.parser().format_help(), CYRILLIC)
        for key in demo.SAMPLES:
            state = demo.sample(key)
            self.assertNotRegex(client.describe(state, {"gpu": 100}), CYRILLIC)
            for name in state.limits:
                self.assertNotRegex(" ".join(client.label_for(name, state.vendor)), CYRILLIC)
        for lang, word in (("ru", "Длительный"), ("en", "Sustained")):
            result = subprocess.check_output(
                [str(ROOT / "legion-power"), "--lang", lang, "demo", "amd-8", "--text"],
                cwd=self.cfg, text=True, timeout=10)
            self.assertIn(word, result)
        self.assertFalse((self.cfg / "legion-power").exists())

    def test_language_does_not_change_limits_or_snapshots(self):
        rig = Rig()
        self.addCleanup(rig.close)
        state = rig.state()
        saved = self.cfg / "custom.json"
        client.save(saved, state)
        before = client.request(state, "limits", {"spl": 59})
        i18n.select("en")
        self.assertEqual(client.request(state, "limits", {"spl": 59}), before)
        self.assertEqual(client.load(saved, state), state.values())
        self.assertEqual(client.snapshot(state), json.loads(saved.read_text()))
        self.assertEqual(core.unit("tau"), "s")
        self.assertEqual(core.unit("ctgp"), "W")
        with self.assertRaisesRegex(core.PowerError, "accepts"):
            core.plan_limits(state, {"ctgp": 10000})
        self.assertFalse(rig.writes)

    def test_same_sample_in_two_languages(self):
        data = monitor.example(30, "balanced")
        data.sensors.append(monitor.Sensor("Вентилятор 3", 0, "об/мин", "hwmon"))
        self.assertIn("Вентилятор 3  0 об/мин", monitor.describe(data))
        i18n.select("en")
        text = monitor.describe(data)
        self.assertNotRegex(text, CYRILLIC)
        self.assertIn("Fan 3  0 RPM", text)
        self.assertIn("Balanced", text)
        self.assertIn("Not charging", text)
        self.assertEqual(monitor.format_value(1.2, "Вт", 1), "1.2 W")
        i18n.select("ru")
        self.assertEqual(monitor.format_value(1.2, "Вт", 1), "1,2 Вт")

    def test_subcommand_help_uses_selected_language(self):
        for language, header, hint in (("ru", "Использование", "показать справку"),
                                       ("en", "usage", "show this help")):
            help_text = subprocess.check_output(
                [str(ROOT / "legion-power"), "--lang", language, "monitor", "--help"],
                cwd=self.cfg, text=True, timeout=5)
            self.assertEqual(help_text.count(header + ":"), 1)
            self.assertIn(hint, help_text)

    def test_english_helper_compatibility_and_dispatch(self):
        i18n.select("en")
        helper = self.cfg / "core.py"
        request = {"operation": "auth-check"}
        for supported, expected in ((b"--request", "--request"), (b"--request-en", "--request-en")):
            helper.write_bytes(supported)
            with patch.object(client, "system_helper", return_value=str(helper)), \
                    patch.object(client.os, "geteuid", return_value=1000), \
                    patch.object(client, "_exchange", return_value=True) as exchange:
                self.assertEqual(client.send(request), "sudo")
                exchange.assert_called_once()
                args, payload = exchange.call_args.args
                self.assertEqual(args, ["/usr/bin/sudo", "-n", "--", str(helper), expected])
                self.assertEqual(json.loads(payload), request)

    def test_localized_helper_accepts_only_fixed_argument(self):
        program = ROOT / "legion_power/core.py"
        for flag, msg in (("--request", "авторизация"), ("--request-en", "authorization")):
            if os.geteuid() == 0:
                self.skipTest("Test is for unprivileged users")
            proc = subprocess.run(["/usr/bin/python3", "-I", program, flag],
                                  capture_output=True, text=True, timeout=5)
            self.assertEqual(proc.returncode, 1)
            self.assertIn(msg, proc.stderr)
            self.assertFalse(proc.stdout)
