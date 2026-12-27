import json
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from legion_power import client
from legion_power.cli import parse_pairs, defaults
from legion_power.core import execute, plan_limits, PowerError, MODES, GAMEZONE
from .hardware_fixture import Rig, put, DATA


class TestHardware(TestCase):
    def setUp(self):
        self.hw = Rig()
        self.addCleanup(self.hw.close)
        self.sleep = patch("legion_power.core.time.sleep")
        self.sleep.start()
        self.addCleanup(self.sleep.stop)
        self.old = self.hw.state()
        self.spl = self.old.limits["spl"].path
        self.mode = self.hw.dev / "profile"

    def run_op(self, op, data):
        execute(self.hw, client.request(self.hw.state(), op, data))

    def test_native_paths_and_legacy_are_distinct(self):
        legacy = self.hw.root / "firmware/acpi/platform_profile"
        put(legacy, "low-power")
        fake = self.hw.dev.with_name("platform-profile-0")
        put(fake / "name", "ideapad-laptop")
        put(fake / "profile", "performance")
        self.assertEqual(self.hw.state().mode, "custom")
        self.assertEqual(self.hw.state().choices, tuple(MODES))
        for mode in MODES:
            self.run_op("profile", mode)
            self.assertEqual(self.hw.state().mode, mode)
        self.assertEqual(legacy.read_text(), "low-power\n")
        self.assertEqual((fake / "profile").read_text(), "performance\n")

    def test_only_lenovo(self):
        put(self.hw.dmi / "sys_vendor", "Not Lenovo")
        with self.assertRaises(PowerError):
            self.hw.state()

    def test_native_over_extra(self):
        path = self.hw.limit("ctgp", self.hw.native)
        put(path / "current_value", 90)
        self.assertEqual(self.hw.state().values()["ctgp"], 90)
        self.run_op("limits", {"ctgp": 85})
        self.assertEqual(self.hw.state().values()["ctgp"], 85)
        self.assertEqual(self.old.limits["ctgp"].path.joinpath("current_value").read_text(), "65\n")

    def test_extreme_has_no_write_path(self):
        for choice in ("max-power", "extreme", "unknown", "../../../etc/shadow", "low-power\ncustom"):
            with self.assertRaises(PowerError):
                self.hw.switch(self.old, choice)
        self.assertEqual(self.hw.writes, [])

    def test_repeated_mode_is_not_reapplied(self):
        self.run_op("profile", "custom")
        self.assertFalse(self.hw.writes)

    def test_profile_does_not_stick(self):
        self.hw.after_write = lambda *_: put(self.mode, "custom")
        with self.assertRaisesRegex(PowerError, "не подтвердила"):
            self.run_op("profile", "balanced")
        self.assertEqual(len(self.hw.writes), 1)

    def test_missing_gamezone(self):
        self.hw.dev.rename(self.hw.root / "unbound")
        (self.hw.root / "bus/wmi/devices" / GAMEZONE).mkdir(parents=True)
        s = self.hw.state()
        self.assertTrue(s.can_load)
        self.assertFalse(s.mode)
        with self.assertRaises(PowerError):
            self.run_op("limits", {"spl": 55})

    def test_duplicate_gamezone(self):
        put(self.hw.dev.with_name("platform-profile-1") / "name", "lenovo-wmi-gamezone")
        with self.assertRaises(PowerError):
            self.hw.state()

    def test_non_custom_rejected(self):
        put(self.mode, "balanced")
        with self.assertRaises(PowerError):
            self.run_op("limits", {"spl": 51})
        self.assertFalse(self.hw.writes)

    def test_mains_required_not_usb(self):
        usb = self.hw.adapter.with_name("usb")
        put(usb / "type", "USB")
        put(usb / "online", 1)
        for online in (0, "???"):
            put(self.hw.adapter / "online", online)
            with self.assertRaises(PowerError):
                self.run_op("limits", {"spl": 59})
            for mode in ("custom", "performance"):
                with self.assertRaises(PowerError):
                    self.hw.switch(self.hw.state(), mode)
        self.assertFalse(self.hw.writes)
        self.run_op("profile", "low-power")

    def test_bad_key_type_range_or_step_rejects_entire_batch(self):
        for changes in ({"spl": 49}, {"fppt": 151}, {"ctgp": 69}, {"sppt": "70"},
                        {"boost": True}, {"spl": 55.0}, {"spl": -1}, {"..": 87},
                        {"ctgp": []}, {"boost": None}, [], {}, {"spl": 56, "custom": 52},
                        {"spl": 61}, {"sppt": 71}, {"gpu_to_cpu": 3}):
            with self.subTest(data=changes), self.assertRaises(PowerError):
                plan_limits(self.old, changes)
        self.assertFalse(self.hw.writes)

    def test_unavailable_or_corrupt_not_replaced_by_defaults(self):
        for field in ("min_value", "scalar_increment", "current_value", "max_value", "type"):
            self.hw.limit("spl", self.hw.native)
            put(self.spl / field, "???")
            with self.assertRaises(PowerError):
                self.run_op("limits", {"spl": 55})
        self.hw.limit("spl", self.hw.native)
        put(self.spl / "scalar_increment", 0)
        self.assertNotIn("spl", self.hw.state().values())
        self.assertFalse(self.hw.writes)

    def test_atomic_validation_of_partial_changes(self):
        bad = client.request(self.old, "limits", {"spl": 59})
        bad["data"]["ctgp"] = 43
        with self.assertRaises(PowerError):
            execute(self.hw, bad)
        self.assertFalse(self.hw.writes)

    def test_order_and_readback_both_directions(self):
        self.run_op("limits", {"spl": 70, "sppt": 85, "fppt": 102})
        self.assertEqual(self.hw.writes, [("ppt_pl3_fppt", "102"), ("ppt_pl2_sppt", "85"),
                                         ("ppt_pl1_spl", "70")])
        self.run_op("limits", {"spl": 60, "sppt": 60, "fppt": 70})
        self.assertEqual(self.hw.writes[-3:], [("ppt_pl1_spl", "60"), ("ppt_pl2_sppt", "60"),
                                              ("ppt_pl3_fppt", "70")])
        self.assertEqual(self.hw.state().values(), self.old.values())

    def test_zero_boost_is_a_real_value(self):
        self.assertEqual(self.hw.state().values()["boost"], 0)
        self.run_op("limits", {"boost": 10, "gpu_to_cpu": 5, "ctgp": 80})
        self.run_op("limits", {"boost": 0, "gpu_to_cpu": 0, "ctgp": 65})
        self.assertEqual(self.hw.state().values(), self.old.values())

    def test_changes_during_auth(self):
        payload = client.request(self.old, "limits", {"spl": 59})
        put(self.spl / "current_value", 55)
        with self.assertRaises(PowerError):
            execute(self.hw, payload)
        put(self.mode, "balanced")
        with self.assertRaises(PowerError):
            execute(self.hw, payload)
        self.assertFalse(self.hw.writes)

    def test_rollback_after_second_write(self):
        def fail(*_):
            if len(self.hw.writes) == 2:
                raise OSError("test")
        self.hw.after_write = fail
        with self.assertRaisesRegex(PowerError, "восстановлены"):
            self.run_op("limits", {"spl": 55, "ctgp": 60})
        self.assertEqual(len(self.hw.writes), 4)
        self.assertEqual(self.hw.state().values(), self.old.values())

    def test_rollback_after_ignored_write(self):
        def ignore(path, _):
            if len(self.hw.writes) == 2:
                put(path, 65)
        self.hw.after_write = ignore
        with self.assertRaisesRegex(PowerError, "восстановлены"):
            self.run_op("limits", {"spl": 55, "ctgp": 60})
        self.assertEqual(self.hw.state().values(), self.old.values())

    def test_no_blind_rollback_on_external_change(self):
        for action in (lambda: put(self.mode, "low-power"),
                       lambda: put(self.hw.adapter / "online", 0),
                       lambda: put(self.spl / "current_value", 53)):
            self.hw.writes.clear()
            put(self.spl / "current_value", 60)
            put(self.mode, "custom")
            put(self.hw.adapter / "online", 1)
            self.hw.after_write = lambda *_: action()
            with self.assertRaisesRegex(PowerError, "подтвердить возврат"):
                self.run_op("limits", {"spl": 59})
            self.assertEqual(len(self.hw.writes), 1)

    def test_probe_restores_and_limits_scope(self):
        self.run_op("probe", {"spl": 59})
        self.assertEqual(self.hw.writes, [("ppt_pl1_spl", "59"), ("ppt_pl1_spl", "60")])
        self.assertEqual(self.hw.state().values(), self.old.values())
        for bad in ({"spl": 58}, {"ctgp": 70}, {"spl": 59, "ctgp": 60}):
            with self.assertRaises(PowerError):
                self.run_op("probe", bad)
        self.assertEqual(len(self.hw.writes), 2)

    def test_tampered_helper_requests(self):
        ok = client.request(self.old, "profile", "balanced")
        for bad in (None, {}, [], {"operation": "shell"}, ok | {"path": "/tmp/elsewhere"},
                    ok | {"data": "max-power"}, ok | {"operation": "load"},
                    ok | {"model": "other"}, ok | {"before": {"spl": 60}},
                    ok | {"operation": "limits", "data": {"run": True}}):
            with self.subTest(bad=bad), self.assertRaises(PowerError):
                execute(self.hw, bad)
        self.assertFalse(self.hw.writes)

    def test_presets_are_local_data_only(self):
        config = self.hw.root / "config"
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config)}):
            client.preserve(self.old, client.request(self.old, "limits", {"spl": 59}))
            self.run_op("limits", {"spl": 59})
            client.preserve(self.hw.state(), client.request(self.hw.state(), "profile", "balanced"))
            for k, expected in (("initial", 60), ("previous", 59)):
                file = client.snapshot_path(k)
                self.assertEqual(client.load(file, self.hw.state())["spl"], expected)
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            file.write_text('{"profile":"custom","version":1,"model":"other","limits":{"spl":55}}')
            with self.assertRaises(PowerError):
                client.load(file, self.old)
            file.write_text(json.dumps(client.snapshot(self.old) | {"limits": {"spl": 999}}))
            with self.assertRaises(PowerError):
                client.load(file, self.old)
            file.write_text('x' * 4097)
            with self.assertRaises(PowerError):
                client.load(file, self.old)
            self.assertEqual(self.hw.state().values()["spl"], 59)

    def test_defaults_are_validated(self):
        put(self.spl / "default_value", 900)
        self.assertNotIn("spl", defaults(self.hw.state()))
        self.assertEqual(defaults(self.old), {k: v[4] for k, v in DATA.items()})

    def test_cli_input(self):
        self.assertEqual(parse_pairs(["ctgp=65", "boost=0"]), {"ctgp": 65, "boost": 0})
        for bad in (["spl=55", "spl=59"], ["ctgp=3.5"], ["spl="], ["spl=+55"], ["ctgp"]):
            with self.assertRaises(PowerError):
                parse_pairs(bad)
