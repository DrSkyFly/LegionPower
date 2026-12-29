"""Profile previews, separate fan operations and per-chiplet readings."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from legion_power import client, core, demo, monitor
from .hardware_fixture import Rig, put


class CustomTest(TestCase):
    def setUp(self):
        hw = self.hw = Rig()
        self.addCleanup(hw.close)
        hw.limit("cpu_temp", hw.extra, (85, 85, 100, 1, 100))
        hw.limit("gpu_temp", hw.extra, (75, 75, 87, 1, 87))
        for mode, attr in core.STANDARD.items():
            for key, n in (demo._PRESETS[mode] | {"cpu_temp": 100, "gpu_temp": 87}).items():
                put(hw.extra / core.ATTRS[key] / attr, n)
        self.flag = hw.extra / "fan_full_speed"
        put(self.flag, 0)
        put(hw.root / "module/legion_power_extra/version", "0.4.0")
        self.before = hw.state()
        pause = patch.object(core.time, "sleep")
        self.sleep = pause.start()
        self.addCleanup(pause.stop)

    def test_edit_moves_only_crossed_limits_and_defers_writes(self):
        state = self.before
        pending = {"ctgp": 75, "cpu_temp": 89}
        first = client.edit_limit(state, pending, "spl", 65)
        self.assertEqual(first, pending | {"spl": 65, "sppt": 65})
        high = client.edit_limit(state, first, "spl", 115)
        self.assertEqual(high, pending | {"spl": 115, "sppt": 115, "fppt": 115})
        self.assertEqual(client.edit_limit(state, high, "spl", 60),
                         pending | {"sppt": 115, "fppt": 115})
        middle = client.edit_limit(state, high, "sppt", 90)
        self.assertEqual(middle, pending | {"spl": 90, "sppt": 90, "fppt": 115})
        peak = client.edit_limit(state, middle, "fppt", 70)
        self.assertEqual(peak, pending | {"spl": 70, "sppt": 70})
        self.assertEqual(client.edit_limit(state, peak, "sppt", 60), pending)
        self.assertEqual(pending, {"ctgp": 75, "cpu_temp": 89})
        self.assertFalse(self.hw.writes)
        with self.assertRaises(core.PowerError):
            client.request(state, "limits", {"spl": 115})
        plan = client.edit_limit(state, {}, "spl", 115)
        core.execute(self.hw, client.request(state, "limits", plan))
        self.assertEqual(self.hw.writes, [(core.ATTRS[k], "115") for k in ("fppt", "sppt", "spl")])

    def test_edit_uses_actual_steps_and_read_only_neighbours(self):
        # Grids start at 50, 61 and 70 W. With a fixed peak at 80 W, the
        # highest short-term step is 76 W, which also caps the sustained limit.
        self.hw.limit("spl", self.hw.native, (60, 50, 111, 2, 70))
        self.hw.limit("sppt", self.hw.native, (61, 61, 130, 5, 86))
        self.hw.limit("fppt", self.hw.native, (80, 70, 150, 5, 100))
        state = self.hw.state()
        self.assertEqual(client.edit_limit(state, {}, "spl", 72), {"spl": 72, "sppt": 76})
        high = client.edit_limit(state, {}, "spl", 110)
        self.assertEqual(high, {"spl": 110, "sppt": 111, "fppt": 115})
        self.assertEqual(client.edit_limit(state, high, "fppt", 70), {"spl": 66, "sppt": 66, "fppt": 70})
        (self.hw.native / core.ATTRS["fppt"] / "current_value").chmod(0o444)
        state = self.hw.state()
        capped = client.edit_limit(state, {}, "spl", 110)
        self.assertEqual(capped, {"spl": 76, "sppt": 76})
        self.assertEqual(core.plan_limits(state, capped), capped)
        self.assertFalse(self.hw.writes)

    def test_edit_with_missing_stages_and_separate_load_limits(self):
        state = demo.sample("amd-10")
        # Missing PL2 must not hide a valid PL3 or invent a PL2 value.
        state = replace(state, limits={k: v for k, v in state.limits.items() if k != "sppt"})
        first = client.edit_limit(state, {}, "spl", 115)
        self.assertEqual(first, {"spl": 115, "fppt": 115})
        down = client.edit_limit(state, first, "ipl", 80)
        self.assertEqual(down, {"spl": 80, "fppt": 80, "ipl": 80})
        mixed = client.edit_limit(state, down, "sppt_cl", 105)
        self.assertEqual(mixed, down | {"sppt_cl": 105, "fppt_cl": 105, "ipl_cl": 105})
        self.assertEqual(core.plan_limits(state, mixed), mixed)
        base = demo.sample("intel-10")
        self.assertEqual(client.edit_limit(base, {"tau": 41}, "spl", 180),
                         {"tau": 41, "spl": 180, "sppt": 180})

    def test_read_only_floor_and_impossible_firmware_ranges(self):
        self.hw.limit("spl", self.hw.native, (85, 50, 115, 1, 70))
        self.hw.limit("sppt", self.hw.native, (91, 61, 130, 5, 86))
        self.hw.limit("fppt", self.hw.native, (100, 70, 150, 5, 100))
        (self.hw.native / core.ATTRS["spl"] / "current_value").chmod(0o444)
        state = self.hw.state()
        self.assertEqual(client.edit_limit(state, {}, "fppt", 70), {"sppt": 86, "fppt": 90})
        self.hw.limit("fppt", self.hw.native, (70, 70, 80, 1, 75))
        with self.assertRaises(core.PowerError):
            client.edit_limit(self.hw.state(), {}, "sppt", 96)
        self.assertFalse(self.hw.writes)

    def test_preview_all_three_without_writing(self):
        state = self.before
        self.assertEqual(list(state.presets), list(core.STANDARD))
        for mode in core.STANDARD:
            with self.subTest(mode=mode):
                values = client.copy_profile(state, mode, {"ctgp": 85, "spl": 57})
                self.assertEqual(state.values() | values, state.presets[mode])
                self.assertEqual(len(state.presets[mode]), 10)
                self.assertNotIn("fan_full_speed", values)
        self.assertEqual(self.hw.state(), state)
        self.assertFalse(self.hw.writes)
        for bad in ("max-power", "custom", "unavailable"):
            with self.assertRaises(core.PowerError):
                client.copy_profile(state, bad, {})

    def test_missing_and_invalid_values_do_not_erase_edits(self):
        row = self.hw.extra / "gpu_nv_ctgp" / "profile_balanced"
        temp = self.hw.extra / "cpu_temp" / "profile_balanced"
        temp.unlink()
        for bad in (0, 76, 125, "broken", "0x4b"):
            put(row, bad)
            state = self.hw.state()
            preview = client.copy_profile(state, "balanced", {"ctgp": 90, "cpu_temp": 93, "boost": 25})
            self.assertEqual(preview["ctgp"], 90)
            self.assertEqual(preview["cpu_temp"], 93)
            self.assertNotIn("boost", preview)
            self.assertNotIn("ctgp", state.presets["balanced"])
        row.unlink()
        row.symlink_to(self.hw.extra / "gpu_nv_ctgp/default_value")
        self.assertNotIn("ctgp", self.hw.state().presets["balanced"])
        put(self.hw.extra / "ppt_pl1_spl/profile_low_power", 95)
        with self.assertRaises(core.PowerError):
            client.copy_profile(self.hw.state(), "low-power", {})
        self.assertFalse(self.hw.writes)

    def test_absence_does_not_read_current_values_as_other_profiles(self):
        put(self.hw.dev / "choices", "balanced custom")
        self.assertEqual(list(self.hw.state().presets), ["balanced"])
        put(self.hw.dmi / "product_name", "OTHER")
        self.assertEqual(self.hw.state().presets, {})
        self.assertIsNone(self.hw.state().fan_full_speed)
        self.assertFalse(self.hw.writes)

    def test_fan_does_not_depend_on_validity_of_pending_edits(self):
        original = self.before
        with self.assertRaises(core.PowerError):
            core.plan_limits(original, {"spl": 110})
        with patch.object(client, "save", side_effect=AssertionError("unexpected snapshot")):
            for enabled in (True, False):
                state = self.hw.state()
                payload = client.request(state, "fan", enabled)
                client.preserve(state, payload)
                core.execute(self.hw, payload)
                self.assertEqual(self.hw.state(), replace(original, fan_full_speed=enabled))
                self.assertNotIn("fan_full_speed", client.snapshot(state)["limits"])
                with self.assertRaises(core.PowerError):
                    core.execute(self.hw, payload)
        self.assertEqual(self.hw.writes, [("legion_power_extra", "1"), ("legion_power_extra", "0")])

    def test_fan_cannot_be_set_via_limits_or_injected_request(self):
        request = client.request(self.before, "fan", True)
        for value in (1, 0, "max", -1, None, [True], {"enabled": True}):
            with self.subTest(value=value), self.assertRaises(core.PowerError):
                core.execute(self.hw, request | {"data": value})
        for payload in (request | {"operation": "fan-probe"},
                        request | {"operation": "limits", "data": {"fan_full_speed": 1}},
                        request | {"path": "/tmp/x"}):
            with self.assertRaises(core.PowerError):
                core.execute(self.hw, payload)
        self.assertFalse(self.hw.writes)

    def test_missing_untrusted_or_changed_fan_switch(self):
        request = client.request(self.before, "fan", True)
        for bad in ("2", "-1", "", "enabled", "00"):
            put(self.flag, bad)
            self.assertIsNone(self.hw.state().fan_full_speed)
            with self.assertRaises(core.PowerError):
                core.execute(self.hw, request)
        put(self.flag, 0)
        self.flag.chmod(0o444)
        self.assertIsNone(self.hw.state().fan_full_speed)
        self.flag.unlink()
        self.assertIsNone(self.hw.state().fan_full_speed)
        self.flag.symlink_to(self.hw.adapter / "online")
        self.assertIsNone(self.hw.state().fan_full_speed)
        self.assertFalse(self.hw.writes)

    def test_fan_guarded_by_ac_device_and_current_custom(self):
        request = client.request(self.before, "fan", True)
        for path, changed, normal in ((self.hw.adapter / "online", 0, 1),
                                       (self.hw.dev / "profile", "balanced", "custom"),
                                       (self.hw.extra / "gpu_nv_ctgp/current_value", 95, 65),
                                       (self.hw.dmi / "bios_version", "other", "LPCN62WW")):
            put(path, changed)
            with self.assertRaises(core.PowerError):
                core.execute(self.hw, request)
            put(path, normal)
        self.assertFalse(self.hw.writes)

    def test_firmware_readback_required(self):
        self.hw.after_write = lambda path, value: put(path, "0")
        with self.assertRaises(core.PowerError):
            core.execute(self.hw, client.request(self.before, "fan", True))
        self.assertEqual(len(self.hw.writes), 1)

    def test_fan_probe_restores_auto_even_if_sampling_fails(self):
        payload = client.request(self.before, "fan-probe")
        core.execute(self.hw, payload)
        self.sleep.assert_called_once_with(6)
        self.assertEqual(self.hw.state(), self.before)
        self.sleep.side_effect = InterruptedError
        with self.assertRaises(InterruptedError):
            core.execute(self.hw, payload)
        self.assertEqual(self.hw.state(), self.before)
        self.assertEqual(self.hw.writes, [("legion_power_extra", "1"), ("legion_power_extra", "0")] * 2)
        put(self.flag, 1)
        with self.assertRaises(core.PowerError):
            core.execute(self.hw, payload)
        self.assertTrue(self.hw.state().fan_full_speed)
        self.assertEqual(len(self.hw.writes), 4)

    def test_fan_probe_restores_after_partial_write(self):
        def fail(path, value):
            if value == "1":
                raise OSError("test")
        self.hw.after_write = fail
        with self.assertRaises(OSError):
            core.execute(self.hw, client.request(self.before, "fan-probe"))
        self.assertEqual(self.hw.state(), self.before)

    def test_demo_fan_state_is_isolated(self):
        sim = demo.Demo(demo.sample("amd-8"), examples=True)
        for op, value in (("fan", True), ("profile", "balanced"), ("profile", "custom")):
            sim.send(client.request(sim.state(), op, value))
        self.assertTrue(sim.state().fan_full_speed)
        self.assertEqual(len(sim.state().presets), 3)
        self.assertFalse(self.hw.writes)

    def test_ccds_are_independent_and_not_duplicated(self):
        path = self.hw.root / "class/hwmon/hwmon1"
        put(path / "name", "k10temp")
        for idx, (name, value) in enumerate((("Tctl", 65000), ("Tccd1", 0), ("CCD2", 61000), ("Tccd3", 62000)), 1):
            put(path / f"temp{idx}_label", name)
            put(path / f"temp{idx}_input", value)
        for mask in range(4):
            expected = set()
            for idx in (1, 2):
                live = bool(mask & (1 << (idx-1)))
                put(path / f"temp{idx+1}_fault", int(not live))
                if live:
                    expected.add(f"CCD{idx}")
            sample = monitor.Sample()
            monitor.hwmon(self.hw.root, sample, False)
            ccds, rest = sample.split_sensors()
            self.assertEqual(set(ccds), expected)
            self.assertEqual([s.name for s in rest], ["CPU · CCD3"])
            self.assertEqual(sample.cpu.temp_c, 65)
            lines = monitor.describe(sample).splitlines()
            for key in ("CCD1", "CCD2"):
                self.assertEqual(lines[1].count(key), int(key in expected))
                self.assertFalse(any(key in row for row in lines[2:]))
