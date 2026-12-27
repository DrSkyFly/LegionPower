"""Temperature safety, standard mode readouts and optional driver telemetry."""
from dataclasses import replace
import json
import subprocess
from unittest import TestCase
from unittest.mock import patch

from legion_power import client, cli, core, demo
from tests.hardware_fixture import Rig, put


class ReadingTest(TestCase):
    def setUp(self):
        self.hw = Rig()
        self.addCleanup(self.hw.close)
        self.hw.limit("cpu_temp", self.hw.extra, (95, 85, 100, 1, 100))
        self.hw.limit("gpu_temp", self.hw.extra, (82, 75, 87, 1, 87))
        self.profile = self.hw.dev / "profile"
        timer = patch.object(core.time, "sleep")
        timer.start()
        self.addCleanup(timer.stop)

    def test_custom_temperatures_are_independent_and_backwards_compatible(self):
        state = self.hw.state()
        self.assertIn("95 °C", client.describe(state))
        self.assertEqual(cli.defaults(state)["gpu_temp"], 87)
        self.assertEqual(client.status(state)["limits"]["cpu_temp"]["unit"], "C")
        snap = self.hw.root / "backup.json"
        client.save(snap, state)
        req = client.request(state, "limits", cli.parse_pairs(["cpu_temp=90", "gpu_temp=80"]))
        core.execute(self.hw, req)
        self.assertEqual(self.hw.state().values(), state.values() | {"cpu_temp": 90, "gpu_temp": 80})
        old = client.load(snap, self.hw.state())
        self.assertEqual(old["cpu_temp"], 95)
        legacy = json.loads(snap.read_text())
        for key in core.THERMAL:
            legacy["limits"].pop(key)
        snap.write_text(json.dumps(legacy))
        self.assertFalse(core.plan_limits(self.hw.state(), client.load(snap, self.hw.state())))
        core.execute(self.hw, client.request(self.hw.state(), "limits", old))
        self.assertEqual(self.hw.state(), state)

    def test_unavailable_outside_ranges_and_probe_no_thermal_write(self):
        for k, n in (("cpu_temp", 84), ("gpu_temp", 74), ("cpu_temp", 101), ("gpu_temp", 88)):
            with self.assertRaisesRegex(core.PowerError, "°C"):
                client.request(self.hw.state(), "limits", {k: n})
        with self.assertRaises(core.PowerError):
            core.execute(self.hw, client.request(self.hw.state(), "probe", {"gpu_temp": 81}))
        put(self.hw.adapter / "online", "0")
        with self.assertRaises(core.PowerError):
            client.request(self.hw.state(), "limits", {"cpu_temp": 94})
        put(self.hw.adapter / "online", "1")
        for low, high in ((0, 100), (85, 500), (75, 75)):
            self.hw.limit("cpu_temp", self.hw.extra, (95, low, high, 1, 95))
            self.assertNotIn("cpu_temp", self.hw.state().values())
        self.assertFalse(self.hw.writes)

    def test_partial_rollback_during_thermal_write(self):
        def fail(*_):
            if len(self.hw.writes) == 2:
                raise OSError("test")
        self.hw.after_write = fail
        before = self.hw.state()
        with self.assertRaisesRegex(core.PowerError, "восстановлены"):
            core.execute(self.hw, client.request(before, "limits", {"spl": 59, "gpu_temp": 80}))
        self.assertEqual(self.hw.state(), before)
        self.assertEqual(len(self.hw.writes), 4)

    def test_standard_mode_does_not_expose_custom_on_lpcn62ww(self):
        put(self.hw.root / "module/legion_power_extra/version", "0.1.0")
        for profile in core.STANDARD:
            put(self.profile, profile)
            state = self.hw.state()
            self.assertFalse(state.limits)
            self.assertIn(client.UPGRADE_EXTRA, client.describe(state))
            with self.assertRaises(core.PowerError):
                client.request(state, "limits", {"cpu_temp": 90})
        self.assertFalse(self.hw.writes)

    def test_firmware_presets_match_exact_active_mode_and_never_accept_writes(self):
        put(self.hw.root / "module/legion_power_extra/version", "0.2.0")
        for mode, value in zip(core.STANDARD, (55, 80, 115)):
            for key, n in (("ctgp", value), ("spl", value - 5), ("boost", 0), ("gpu_temp", 87)):
                put(self.hw.extra / core.ATTRS[key] / core.STANDARD[mode], n)
        for mode, value in zip(core.STANDARD, (55, 80, 115)):
            put(self.profile, mode)
            state = self.hw.state()
            self.assertEqual(state.limits["ctgp"].value, value)
            self.assertEqual(state.limits["spl"].value, value - 5)
            self.assertEqual(state.limits["boost"].value, 0)
            self.assertEqual(state.limits["gpu_temp"].value, 87)
            self.assertFalse(state.values())
            self.assertNotIn("cpu_temp", state.limits)
            self.assertTrue(all(v.preset and not v.editable for v in state.limits.values()))
            self.assertIn("таблицы BIOS", client.describe(state))
            self.assertFalse(cli.defaults(state))
            with self.assertRaises(core.PowerError):
                core.plan_limits(state, {"ctgp": 85})
            path = self.hw.root / "report.json"
            path.write_text(json.dumps(client.report(state, self.hw.release)))
            replay = demo.from_report(path)
            self.assertEqual(client.status(state)["limits"], client.status(replay)["limits"])
        self.assertFalse(self.hw.writes)
        put(self.profile, "custom")
        self.assertEqual(self.hw.state().values()["ctgp"], 65)

    def test_native_standard_readings_hide_custom_ranges(self):
        put(self.hw.dmi / "product_name", "83EY")
        put(self.hw.dmi / "bios_version", "RZCN50WW")
        put(self.profile, "balanced")
        self.hw.limit("cpu_temp", self.hw.native, (104, 85, 100, 1, 95))
        self.hw.limit("ctgp", self.hw.native, (140, 55, 120, 1, 80))
        self.hw.limit("gpu_temp", self.hw.native, (0, 75, 87, 1, 87))
        state = self.hw.state()
        self.assertNotIn("gpu_temp", state.limits)
        self.assertEqual(state.limits["cpu_temp"].value, 104)
        self.assertEqual(state.limits["ctgp"].value, 140)
        self.assertFalse(state.values())
        self.assertTrue(all(v.low is None and v.default is None and not v.preset for v in state.limits.values()))
        self.assertNotIn("55–120", client.describe(state))
        self.assertFalse(self.hw.writes)

    def test_driver_cap_readings_skip_suspended_or_ambiguous_gpus(self):
        put(self.profile, "balanced")
        state = self.hw.state()
        base = self.hw.root / "bus/pci/drivers/nvidia"
        gpu = base / "0000:01:00.0/power/runtime_status"
        zone = self.hw.root / "class/powercap/intel-rapl:0"
        put(zone / "name", "package-0")
        put(zone / "enabled", 1)
        for index, key in enumerate(("long_term", "short_term", "peak")):
            put(zone / f"constraint_{index}_name", key)
            put(zone / f"constraint_{index}_power_limit_uw", (70 + index * 10) * 1_000_000)
        expected = {"cpu_long": 70, "cpu_short": 80}
        with patch.object(client.os, "geteuid", return_value=1000), patch.object(client.subprocess, "run") as query:
            put(gpu, "suspended")
            self.assertEqual(client.driver_limits(self.hw, state), expected)
            put(gpu, "active")
            self.assertFalse(client.driver_limits(self.hw, replace(state, mode="custom")))
            self.assertFalse(client.driver_limits(self.hw, replace(state, simulated=True)))
            query.assert_not_called()
            query.return_value.stdout = b"112.50\n"
            self.assertEqual(client.driver_limits(self.hw, state), expected | {"gpu": 112.5})
            self.assertEqual(query.call_args.args[0], ["/usr/bin/nvidia-smi", "--query-gpu=enforced.power.limit",
                                                       "--format=csv,noheader,nounits"])
            for raw in (b"N/A", b"100\n120\n", b"-1", b"0", b"NaN", b"inf"):
                query.return_value.stdout = raw
                self.assertEqual(client.driver_limits(self.hw, state), expected)
            query.side_effect = subprocess.TimeoutExpired("test", 0.1)
            self.assertEqual(client.driver_limits(self.hw, state), expected)
            query.reset_mock()
            put(base / "0000:02:00.0/power/runtime_status", "active")
            put(zone / "enabled", 0)
            self.assertEqual(client.driver_limits(self.hw, state), {})
            query.assert_not_called()

    def test_demo_preserves_custom_and_never_invents_other_modes_from_a_report(self):
        state = demo.sample("amd-8")
        replay = demo.Demo(state)
        replay.send(client.request(state, "profile", "balanced"))
        self.assertEqual(replay.state().limits, {})
        replay.send(client.request(replay.state(), "profile", "custom"))
        self.assertEqual(replay.state(), state)
        example = demo.Demo(state, examples=True)
        example.send(client.request(state, "limits", {"cpu_temp": 91}))
        for mode in ("balanced", "low-power", "performance", "custom"):
            example.send(client.request(example.state(), "profile", mode))
            if mode != "custom":
                self.assertFalse(example.state().values())
                self.assertNotEqual(example.state().limits["cpu_temp"].value, 91)
        self.assertEqual(example.state().values()["cpu_temp"], 91)
