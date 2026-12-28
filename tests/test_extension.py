"""Cross-check the DKMS ABI and native controls on isolated sysfs trees."""
from unittest import TestCase
from unittest.mock import patch

from legion_power import client, core, demo
from tests.hardware_fixture import Rig, put


class ExtensionTest(TestCase):
    def make(self, variant="intel-10", loaded=True):
        sample = demo.sample(variant)
        hw = Rig(extra=False, vendor="GenuineIntel" if sample.vendor == "Intel" else "AuthenticAMD")
        self.addCleanup(hw.close)
        hw.release = "6.18.71-2-lts"
        for key, value in (("product_version", sample.product), ("product_name", sample.model),
                           ("bios_version", sample.bios)):
            put(hw.dmi / key, value)
        hw.native.parent.rename(hw.root / "parked")
        for guid in (core.GAMEZONE, core.OTHER, core.CAPABILITIES):
            (hw.root / "bus/wmi/devices" / guid).mkdir(parents=True)
        put(hw.package, "Version: 0.5.0")
        if loaded:
            self.attach(hw)
        return hw

    def attach(self, hw):
        put(hw.root / "module/legion_power_extra/version", "0.5.0")
        put(hw.extra / "abi_version", 1)
        for key, attr in core.ATTRS.items():
            path = hw.limit(key, hw.extra, demo._CONTROLS[key])
            put(path / "write_ready", 1)
            put(path / "profile_balanced", demo._CONTROLS[key][0])
        put(hw.extra / "fan_full_speed", 0)  # must be ignored on other platforms

    @patch("legion_power.core.time.sleep")
    def test_six_models_with_shuffled_capabilities_and_available_profiles(self, delay):
        for variant in demo.SAMPLES:
            with self.subTest(variant=variant):
                hw = self.make(variant)
                state = hw.state()
                self.assertTrue(state.extra)
                self.assertEqual(state.extra_version, "0.5.0")
                self.assertEqual(set(state.values()), set(core.ATTRS))
                self.assertEqual(state.presets["balanced"], state.values())
                self.assertIsNone(state.fan_full_speed)
                self.assertFalse(state.can_load_extra)
                self.assertTrue(all(v.source == "extra" for v in state.limits.values()))
                self.assertFalse(hw.writes)
                changes = {key: limit.value + limit.step for key, limit in state.limits.items()}
                core.execute(hw, client.request(state, "limits", changes))
                self.assertEqual(hw.state().values(), changes)
                core.execute(hw, client.request(hw.state(), "limits", state.values()))
                self.assertEqual(hw.state(), state)
                put(hw.dev / "profile", "balanced")
                defaults = hw.state()
                self.assertFalse(defaults.values())
                self.assertTrue(all(v.preset for v in defaults.limits.values()))
                self.assertEqual({k: v.value for k, v in defaults.limits.items()}, state.values())
                put(hw.dev / "profile", "low-power")
                self.assertFalse(hw.state().limits)

    def test_only_load_after_explicit_request_with_matching_marker(self):
        hw = self.make(loaded=False)
        put(hw.package, "Version: 0.4.0")
        self.assertFalse(hw.state().can_load_extra)
        put(hw.package, "Version: 0.5.0")
        hw.limit("spl", hw.native)
        with patch.object(core, "load_module", side_effect=lambda name: self.attach(hw)) as loader:
            state = hw.state()
            self.assertTrue(state.can_load_extra and state.can_connect())
            loader.assert_not_called()
            core.execute(hw, client.request(state, "load"))
            loader.assert_called_once_with("legion_power_extra")
            self.assertTrue(hw.state().extra)
        self.assertFalse(hw.writes)

    def test_optional_extension_can_supply_missing_native_attributes(self):
        hw = self.make(loaded=False)

        def load(name):
            if name == "lenovo_wmi_other":
                raise OSError("No other mode module")
            self.assertEqual(name, "legion_power_extra")
            self.attach(hw)

        with patch.object(core, "load_module", side_effect=load) as loader:
            core.execute(hw, client.request(hw.state(), "load"))
            self.assertEqual(loader.call_count, 2)
        self.assertEqual(len(hw.state().limits), 18)

    def test_indexed_wmi_bus_and_multiple_controllers(self):
        hw = self.make(loaded=False)
        bus = hw.root / "bus/wmi/devices"
        hw.dev.rename(hw.root / "no-profile")
        for i, guid in enumerate((core.GAMEZONE, core.OTHER, core.CAPABILITIES)):
            (bus / guid).rename(bus / f"{guid}-{i}")
        state = hw.state()
        self.assertTrue(state.can_load and state.can_load_other and state.can_load_extra)
        (bus / (core.OTHER + "-1") / "driver").mkdir()
        self.assertFalse(hw.state().can_load_other)
        (bus / (core.GAMEZONE + "-0-bad")).mkdir()
        self.assertTrue(hw.state().can_load)
        (bus / (core.GAMEZONE + "-18")).mkdir()
        self.assertFalse(hw.state().can_load)
        self.assertFalse(hw.state().can_load_extra)

    def test_unknown_abi_and_missing_capabilities(self):
        hw = self.make(loaded=False)
        (hw.root / "bus/wmi/devices" / core.CAPABILITIES).rmdir()
        self.assertFalse(hw.state().can_load_extra)
        self.attach(hw)
        for version in (0, 2, "???"):
            put(hw.extra / "abi_version", version)
            self.assertFalse(hw.state().extra)
            self.assertFalse(hw.state().limits)
        (hw.extra / "abi_version").unlink()
        self.assertFalse(hw.state().extra)
        put(hw.extra / "abi_version", 1)
        put(hw.dmi / "product_version", "IdeaPad 16IRX9")
        self.assertFalse(hw.state().extra)
        put(hw.dmi / "product_family", "Legion Pro 5 16IRX9")
        self.assertTrue(hw.state().extra)

    def test_native_remains_authoritative_and_module_writes_need_confirmation(self):
        hw = self.make()
        native = hw.limit("ctgp", hw.native, (70, 55, 120, 5, 80))
        (native / "current_value").chmod(0o444)
        self.assertEqual(hw.state().limits["ctgp"].source, "native")
        self.assertNotIn("ctgp", hw.state().values())
        boost = hw.extra / core.ATTRS["boost"]
        put(boost / "current_value", 0)
        put(boost / "write_ready", 0)
        state = hw.state()
        self.assertEqual(state.limits["boost"].value, 0)
        self.assertNotIn("boost", state.values())
        (boost / "write_ready").unlink()
        self.assertNotIn("boost", hw.state().values())
        put(boost / "write_ready", 1)
        request = client.request(hw.state(), "limits", {"boost": 5})
        put(boost / "write_ready", 0)
        with self.assertRaises(core.PowerError):
            core.execute(hw, request)
        put(boost / "current_value", "unknown")
        self.assertNotIn("boost", hw.state().limits)
        self.assertFalse(hw.writes)

    def test_kernel_and_model_scope(self):
        for release in ("6.17.0-1-generic", "6.18.71-2-lts", "7.0.0-56-generic",
                        "7.2.11-300.fc45.x86_64", "7.3.11-arch1-2"):
            self.assertTrue(core.extra_supported("83DF", "BIOS", release, "Legion 7 16IRX9"))
        for product in ("Legion Go 16IRX9", "Legion 16IRX11", "LOQ 16IRX9", "Legion 5 16ACH6H"):
            self.assertFalse(core.extra_supported("83DF", "BIOS", "7.0.1", product))
        self.assertFalse(core.extra_supported("83DF", "BIOS", "6.16.0", "Legion Gen 10"))

    def test_native_scalar_is_narrowed_by_bios_and_read_only_flags(self):
        hw = self.make()
        native = hw.limit("ctgp", hw.native, (90, 50, 120, 1, 80))
        peer = hw.limit("ctgp", hw.extra, (90, 60, 110, 5, 80))
        state = hw.state()
        limit = state.limits["ctgp"]
        self.assertEqual((limit.path, limit.low, limit.high, limit.step), (native, 60, 110, 5))
        self.assertTrue(limit.editable)
        with self.assertRaises(core.PowerError):
            client.request(state, "limits", {"ctgp": 93})
        put(peer / "write_ready", 0)
        self.assertNotIn("ctgp", hw.state().values())
        put(peer / "write_ready", 1)
        put(peer / "current_value", 95)
        self.assertNotIn("ctgp", hw.state().values())
        put(peer / "current_value", 90)
        put(peer / "min_value", 40)
        self.assertNotIn("ctgp", hw.state().values())
        self.assertFalse(hw.writes)

    def test_legacy_cpu_zero_below_minimum_uses_checked_companion_only(self):
        hw = self.make()
        native = hw.limit("spl", hw.native, (0, 40, 100, 1, 60))
        peer = hw.limit("spl", hw.extra, (60, 40, 100, 1, 60))
        hw.limit("sppt", hw.native, (0, 0, 0, 1, 0))
        put(hw.native / "ppt_pl2_sppt/min_value", "unknown")
        self.assertNotIn("sppt", hw.state().limits)
        limit = hw.state().limits["spl"]
        self.assertEqual((limit.value, limit.path), (60, peer))
        self.assertTrue(limit.editable)
        (native / "current_value").chmod(0o444)
        self.assertNotIn("spl", hw.state().values())
        (native / "current_value").chmod(0o644)
        put(peer / "max_value", 130)
        self.assertNotIn("spl", hw.state().values())
        put(peer / "max_value", 100)
        put(native / "current_value", 65)
        self.assertNotIn("spl", hw.state().values())
        put(native / "current_value", 0)
        hw.release = "7.2.0"
        self.assertNotIn("spl", hw.state().values())
        self.assertFalse(hw.writes)
