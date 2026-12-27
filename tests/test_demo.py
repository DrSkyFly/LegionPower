import contextlib
from dataclasses import replace
import io
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from legion_power import cli, client, core, demo
from .hardware_fixture import Rig, put


class DemoTest(TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "caps.json"

    def check_cli(self, *args):
        output = io.StringIO()
        with patch.object(cli, "Hardware", side_effect=AssertionError("accessed hardware")), \
                patch.object(client, "send", side_effect=AssertionError("dispatched a write")), \
                contextlib.redirect_stdout(output):
            self.assertEqual(cli.run(cli.parser().parse_args(["demo", *args])), 0)
        return output.getvalue()

    def test_examples_are_offline_and_disjoint(self):
        self.assertEqual(set(demo.SAMPLES), {f"{v}-{g}" for v in ("amd", "intel") for g in (8, 9, 10)})
        for key in demo.SAMPLES:
            data = json.loads(self.check_cli(key, "--json"))
            self.assertEqual(key, f"{data['vendor'].lower()}-{data['generation']}")
            self.assertTrue(data["simulated"])
            self.assertIn("Демо", self.check_cli(key, "--text"))
            self.assertFalse(demo.sample(key).can_connect())

    def test_no_helper_presets_or_load_in_demo(self):
        state = demo.sample("amd-8")
        simulated = demo.Demo(state)
        with patch.object(client, "save") as save, patch.object(client.subprocess, "run") as process:
            req = client.request(state, "limits", {"spl": 61})
            client.preserve(state, req)
            simulated.send(req)
            self.assertEqual(simulated.state().values()["spl"], 61)
            self.assertEqual(demo.sample("amd-8"), state)
            with self.assertRaises(core.PowerError):
                client.send(req)
            with self.assertRaises(core.PowerError):
                simulated.send(req)
            with self.assertRaises(core.PowerError):
                client.request(simulated.state(), "load")
            simulated.send(client.request(simulated.state(), "profile", "balanced"))
            self.assertEqual(simulated.state().mode, "balanced")
            save.assert_not_called()
            process.assert_not_called()
        with self.assertRaises(core.PowerError):
            demo.Demo(replace(state, simulated=False))

    def test_report_and_presets_are_not_interchangeable(self):
        rig = Rig()
        self.addCleanup(rig.close)
        state = rig.state()
        self.path.write_text(json.dumps(client.snapshot(state)))
        with self.assertRaises(core.PowerError):
            demo.from_report(self.path)
        self.path.write_text(json.dumps(client.report(state, "7.0.0-56-generic")))
        with self.assertRaises(core.PowerError):
            client.load(self.path, state)
        replay = demo.from_report(self.path)
        self.assertTrue(replay.simulated)
        with self.assertRaises(core.PowerError):
            client.snapshot(replay)
        self.assertEqual(client.describe(replay).count("Gen 8"), 1)
        self.assertEqual(replay.values(), state.values())
        self.assertEqual(replay.generation, state.generation)
        self.assertEqual(replay.vendor, state.vendor)
        self.assertEqual(client.status(replay)["limits"], client.status(state)["limits"])
        self.assertEqual(json.loads(self.check_cli("--report", str(self.path), "--json"))["limits"],
                         client.status(state)["limits"])
        with self.assertRaises(core.PowerError):
            core.execute(rig, client.request(replay, "limits", {"spl": 59}))
        self.assertFalse(rig.writes)

    def test_report_strips_arbitrary_values(self):
        rig = Rig(mode="PRIVATE")
        self.addCleanup(rig.close)
        for field in ("sys_serial", "product_uuid", "product_serial", "product_version",
                      "product_name", "board_name", "bios_version"):
            put(rig.dmi / field, "PRIVATE")
        rig.vendor = "PRIVATE"
        put(rig.dev / "choices", "PRIVATE max-power low-power")
        data = client.report(rig.state(), "7.2.1-PRIVATE")
        text = json.dumps(data)
        self.assertNotIn("PRIVATE", text)
        self.assertNotIn("max-power", text)
        self.assertNotIn(str(rig.root), text)
        self.assertNotIn("product", data)
        self.assertEqual(data["kernel"], "7.2.1")
        self.assertIsNone(data["bios"])
        self.assertIsNone(data["mode"])
        self.assertEqual(data["choices"], ["low-power"])
        self.assertFalse(rig.writes)

    def test_bad_report_fields(self):
        valid = client.report(demo.sample("intel-9"), "7.4.0")
        for field, value in (("format", 1), ("generation", True), ("generation", 10.0), ("model", "../xx"),
                             ("bios", "private"), ("choices", ["custom", "custom"]), ("choices", [{}]),
                             ("mode", "max-power"), ("mode", []), ("ac", "yes"), ("extra", 1),
                             ("limits", []), ("limits", {"cpu_temp": 88})):
            self.path.write_text(json.dumps(valid | {field: value}))
            with self.subTest(field=field), self.assertRaises(core.PowerError):
                demo.from_report(self.path)
        for field, value in (("step", 1.0), ("value", True), ("raw_step", []), ("unit", "s"),
                             ("attribute", "/sys/path"), ("source", "external"), ("writable", 1)):
            item = valid["limits"]["spl"] | {field: value}
            self.path.write_text(json.dumps(valid | {"limits": {"spl": item}}))
            with self.subTest(field=field), self.assertRaises(core.PowerError):
                demo.from_report(self.path)
        for raw in ("", "[", "x" * 65537, "[]", "true", "null"):
            self.path.write_text(raw)
            with self.assertRaises(core.PowerError):
                demo.from_report(self.path)

    def test_ignore_untrusted_paths_and_recompute_editability(self):
        data = client.report(demo.sample("intel-9"), "7.2")
        data.update(operation="load", simulated=False, can_load=True)
        data["limits"]["spl"].update(step=0, editable=True, path="/sys/never", reason="PRIVATE")
        self.path.write_text(json.dumps(data))
        replay = demo.from_report(self.path)
        self.assertTrue(replay.simulated)
        self.assertFalse(replay.can_connect())
        self.assertNotIn("spl", replay.values())
        self.assertNotIn("PRIVATE", client.describe(replay))
        self.assertFalse(replay.limits["spl"].path.is_absolute())
