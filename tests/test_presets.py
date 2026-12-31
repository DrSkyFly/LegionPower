"""Local preset files, strict validation and CLI dispatch on a fake controller."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from legion_power import cli, client, core, demo, i18n, presets
from .hardware_fixture import Rig, put


class PresetsTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = patch.dict(os.environ, XDG_CONFIG_HOME=tmp.name)
        config.start()
        self.addCleanup(config.stop)
        self.path = client.snapshot_path("presets")
        self.hw = Rig()
        self.addCleanup(self.hw.close)
        self.hw.limit("cpu_temp", self.hw.extra, (85, 85, 100, 1, 100))
        self.hw.limit("gpu_temp", self.hw.extra, (75, 75, 87, 1, 87))
        put(self.hw.extra / "fan_full_speed", 0)
        self.state = self.hw.state()
        self.addCleanup(i18n.select, i18n.preference)
        i18n.select("en")

    def test_round_trip_full_editor_values_and_private_file(self):
        self.assertFalse(presets.available(self.state))
        self.assertFalse(self.path.exists())
        first = presets.save(self.state, "  Ночь  ")
        changes = client.edit_limit(self.state, {"ctgp": 85, "gpu_temp": 80}, "spl", 90)
        second = presets.save(self.state, "Игры / FPS", changes)
        self.assertEqual(presets.available(self.hw.state()), [first, second])
        self.assertEqual(first.name, "Ночь")
        self.assertEqual(first.limits, self.state.values())
        self.assertEqual(second.limits, self.state.values() | changes)
        self.assertEqual(second.plan(self.state), changes)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertNotIn("fan_full_speed", self.path.read_text())
        self.assertNotIn(first.name, json.dumps(client.report(self.state, self.hw.release), ensure_ascii=False))
        self.assertNotIn(second.name, json.dumps(client.status(self.state), ensure_ascii=False))
        self.assertFalse(self.hw.writes)

    def test_duplicate_names_rename_replace_delete_and_stale_edits(self):
        a = presets.save(self.state, "Café")
        b = presets.save(self.state, "B", {"spl": 55})
        for name in ("", "  ", "x" * 41, "a\nb", "a\u202eb", " CAFE\u0301 "):
            with self.subTest(name=name), self.assertRaises(core.PowerError):
                presets.save(self.state, name)
        with self.assertRaises(core.PowerError):
            presets.rename(b, "café")
        new = presets.rename(a, "Работа")
        self.assertEqual(presets.find(self.state, " рабОта "), new)
        updated = presets.save(self.state, "Работа", {"ctgp": 75}, previous=new)
        with self.assertRaises(core.PowerError):
            presets.delete(new)
        with self.assertRaises(core.PowerError):
            presets.save(self.state, "Работа", previous=new)
        self.assertEqual(presets.available(self.state), [updated, b])
        presets.delete(updated)
        self.assertEqual(presets.available(self.state), [b])
        self.assertFalse(self.hw.writes)

    def test_never_overwrite_an_unreadable_catalog(self):
        presets.save(self.state, "A")
        for raw in (b"{}", b"broken", b"x" * (presets.MAX_BYTES + 1),
                    b'{"version":true,"presets":[]}', b'{"version":1,"presets":[null]}'):
            self.path.write_bytes(raw)
            with self.assertRaises(core.PowerError):
                presets.save(self.state, "New")
            self.assertEqual(self.path.read_bytes(), raw)
        other = self.path.with_name("elsewhere")
        self.path.rename(other)
        self.path.symlink_to(other)
        with self.assertRaises(core.PowerError):
            presets.save(self.state, "New")
        self.assertEqual(other.read_bytes(), raw)

    def test_names_are_data_and_atomic_write_failure_keeps_previous_file(self):
        old = presets.save(self.state, "../../previous")
        self.assertFalse(client.snapshot_path("previous").exists())
        with patch.object(os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            presets.save(self.state, "B")
        self.assertEqual(presets.available(self.state), [old])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_invalid_values_do_not_reach_helper(self):
        item = presets.save(self.state, "A")
        for edits in ({"spl": 90}, {"ctgp": 66}, {"boost": True}, {"cpu_temp": 84},
                      {"fan_full_speed": 1}, {"unknown": 10}):
            with self.subTest(edits=edits), self.assertRaises(core.PowerError):
                replace(item, limits=item.limits | edits).plan(self.state)
        with self.assertRaises(core.PowerError):
            presets.save(self.state, "B", {"spl": 100})
        for state in (replace(self.state, mode="balanced"), replace(self.state, ac=False),
                      replace(self.state, model="OTHER"), replace(self.state, simulated=True)):
            with self.assertRaises(core.PowerError):
                item.plan(state)
        self.hw.limit("tau", self.hw.native, (60, 1, 100, 1, 50))
        with self.assertRaises(core.PowerError):
            item.plan(self.hw.state())
        self.assertFalse(self.hw.writes)

    def test_models_and_demo_are_isolated_and_legacy_snapshot_is_untouched(self):
        saved = client.snapshot_path("saved")
        client.save(saved, self.state, {"spl": 55})
        old = saved.read_bytes()
        other = replace(self.state, model="OTHER")
        a = presets.save(self.state, "Desk")
        b = presets.save(other, "Desk")
        self.assertEqual(presets.available(other), [b])
        self.assertEqual(presets.available(self.state), [a])
        with patch.object(client, "snapshot_path", side_effect=AssertionError("real config")):
            sample = demo.sample("amd-8")
            self.assertFalse(presets.available(sample))
            with self.assertRaises(core.PowerError):
                presets.save(sample, "Demo")
        self.assertEqual(saved.read_bytes(), old)
        self.assertEqual(client.load(saved, self.state)["spl"], 55)

    def test_round_trip_all_six_layouts_without_assuming_specific_controls(self):
        for layout in demo.SAMPLES:
            with self.subTest(layout=layout):
                # Use the synthetic ranges with a private catalog. No sender.
                state = replace(demo.sample(layout), simulated=False)
                edits = client.edit_limit(state, {}, "spl", state.limits["spl"].low)
                if "tau" in state.values():
                    edits["tau"] = state.limits["tau"].high
                presets.save(state, "Quiet", edits)
                item = presets.find(state, "Quiet")
                self.assertEqual(item.limits, state.values() | edits)
                self.assertEqual(item.plan(state), core.plan_limits(state, edits))

    def test_cli_switch_and_rollback_preserve_fan_and_profile(self):
        def invoke(*args):
            stream = io.StringIO()
            with redirect_stdout(stream):
                self.assertEqual(cli.run(cli.parser().parse_args(["preset", *args])), 0)
            return stream.getvalue()

        calls = []

        def send(req):
            calls.append(req)
            core.execute(self.hw, req)

        with patch.object(os, "geteuid", return_value=1000), patch.object(cli, "Hardware", return_value=self.hw), \
                patch.object(client, "send", send), patch.object(core.time, "sleep"):
            invoke("save", "Work")
            presets.save(self.state, "Night", {"ctgp": 55, "cpu_temp": 90, "spl": 58})
            self.assertIn("* Work", invoke("list"))
            self.assertIn("55", invoke("apply", "Night", "--dry-run"))
            invoke("apply", "Work")
            self.assertFalse(self.hw.writes or calls or client.snapshot_path("previous").exists())
            invoke("apply", "Night")
            self.assertEqual(len(calls), 1)
            self.assertNotIn("Night", json.dumps(calls[0]))
            self.assertEqual(calls[0]["data"], {"spl": 58, "ctgp": 55, "cpu_temp": 90})
            self.assertIn("* Night", invoke("list"))
            self.assertEqual(client.load(client.snapshot_path("previous"), self.state), self.state.values())
            self.assertEqual(self.hw.state().fan_full_speed, self.state.fan_full_speed)
            self.assertEqual(self.hw.state().mode, "custom")
            invoke("apply", "Work")
            self.assertEqual(self.hw.state(), self.state)
            self.assertEqual(len(calls), 2)
