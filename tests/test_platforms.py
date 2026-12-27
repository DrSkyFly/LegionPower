"""Exercise the production discovery + privileged validation against temporary sysfs."""
import json
from unittest import TestCase
from unittest.mock import patch

from legion_power import client, core, demo
from legion_power.cli import defaults, parse_pairs
from .hardware_fixture import Rig, put


class PlatformTest(TestCase):
    def setUp(self):
        delay = patch("legion_power.core.time.sleep")
        delay.start()
        self.addCleanup(delay.stop)

    def rig(self, name="intel-10", all_controls=False):
        sample = demo.sample(name)
        rig = Rig(extra=False, vendor="GenuineIntel" if sample.vendor == "Intel" else "AuthenticAMD")
        self.addCleanup(rig.close)
        for field, value in (("product_name", sample.model), ("product_version", sample.product),
                             ("bios_version", sample.bios)):
            put(rig.dmi / field, value)
        rig.native.parent.rename(rig.root / "parked")
        rig.release = "7.0.0-test" if sample.extra else "7.2.0-test"
        for key in core.ATTRS if all_controls else sample.limits:
            data = demo._CONTROLS[key] if all_controls else None
            if not data:
                v = sample.limits[key]
                data = (v.value, v.low, v.high, v.step, v.default)
            rig.limit(key, rig.extra if sample.extra and key in core.EXTRA_KEYS else rig.native, data)
        return rig

    def test_six_platforms_detection_change_and_return(self):
        expected = {
            "amd-8": "spl sppt fppt cross ctgp boost gpu_to_cpu offset cpu_temp gpu_temp",
            "intel-8": "spl sppt tau cross ctgp boost offset cpu_temp gpu_temp",
            "amd-9": "spl sppt fppt apu_spl cpu_temp",
            "intel-9": "spl sppt",
            "amd-10": "spl sppt fppt ipl spl_cl sppt_cl fppt_cl ipl_cl ctgp boost gpu_to_cpu bpl cpu_temp gpu_temp",
            "intel-10": "spl sppt tau cross ctgp boost offset cpu_temp gpu_temp",
        }
        for name, keys in expected.items():
            with self.subTest(scenario=name):
                rig = self.rig(name)
                state = rig.state()
                self.assertEqual(state.vendor.lower(), name.split("-")[0])
                self.assertEqual(state.generation, int(name.split("-")[1]))
                self.assertEqual(list(state.limits), keys.split())
                self.assertEqual(state.extra, name == "amd-8")
                self.assertEqual(state.choices, tuple(core.MODES))
                self.assertFalse(state.simulated)
                self.assertTrue(state.editing)
                self.assertFalse(rig.writes)
                for key, limit in state.limits.items():
                    # Every available setting is changed and restored, only in the temporary tree.
                    n = limit.value - limit.step if limit.value > limit.low else limit.value + limit.step
                    core.execute(rig, client.request(state, "limits", {key: n}))
                    self.assertEqual(rig.state().values(), state.values() | {key: n})
                    core.execute(rig, client.request(rig.state(), "limits", {key: limit.value}))
                    self.assertEqual(state, rig.state())
                for mode in state.choices:
                    core.execute(rig, client.request(rig.state(), "profile", mode))
                    self.assertEqual(rig.state().mode, mode)

    def test_full_kernel_allowlist(self):
        rig = self.rig(all_controls=True)
        for key in ("temp1_input", "cpu_temp_offset", "gpu_mode", "dgpu_boost_clk", "dgpu_enable",
                    "dgpu_didvid", "ppt_unsupported", "gpu_nv_ctgp_test"):
            put(rig.native / key / "current_value", 45)
        state = rig.state()
        self.assertEqual(len(state.values()), 18)
        self.assertEqual(set(state.limits), set(core.CPU + core.CROSS + core.GPU + core.THERMAL))
        self.assertEqual(set(state.limits), set(client.LABELS))
        self.assertEqual(set(defaults(state)), set(state.limits))
        for key, info in client.status(state)["limits"].items():
            self.assertEqual(info["unit"], "C" if key in ("cpu_temp", "gpu_temp") else "s" if key == "tau" else "W")
            self.assertEqual(info["source"], "native")
            self.assertTrue(info["editable"])
            self.assertEqual(info["attribute"], core.ATTRS[key])
        target = {k: v.value + v.step for k, v in state.limits.items()}
        encoded = json.dumps(client.request(state, "limits", target), separators=(",", ":"))
        self.assertLess(len(encoded), 4096)
        self.assertNotIn(str(rig.root), encoded)
        core.execute(rig, json.loads(encoded))
        self.assertEqual(rig.state().values(), target)
        core.execute(rig, client.request(rig.state(), "limits", state.values()))
        self.assertEqual(state, rig.state())

    def test_dmi_names_are_hints_only(self):
        for gen, names in ((8, ("Legion Slim 7 16APH8", "LEGION 16IRX8H", "Legion R9000P ARX8")),
                           (9, ("Legion Gen 9", "Legion 7 16IRX9", "Legion Slim 5 16AHP9")),
                           (10, ("Legion Pro 7 16AFR10H", "Legion 5 15IAX10", "Legion R9000P AFR10"))):
            for name in names:
                self.assertEqual(core.generation(name), gen)
        for name in ("", "Legion 5 16ACH6H", "Lenovo 16IRX8", "Legion 16IRX11", "Legion Y9000P"):
            self.assertIsNone(core.generation(name))
        rig = self.rig("intel-9")
        put(rig.dmi / "product_version", "")
        rig.vendor = ""
        state = rig.state()
        self.assertIsNone(state.generation)
        self.assertIn("PL1 / SPL", client.describe(state))
        self.assertEqual(set(state.values()), {"spl", "sppt"})

    def test_partial_ladders_do_not_require_pl3(self):
        rig = self.rig()
        state = rig.state()
        self.assertNotIn("fppt", state.limits)
        self.assertIn("PL1 Tau", client.describe(state))
        self.assertIn("56 с", client.describe(state))
        self.assertEqual(parse_pairs(["Pl1=101", "PL2=152", "tau=31"]), {"spl": 101, "sppt": 152, "tau": 31})
        self.assertEqual(parse_pairs(["pl3_cl=80", "PL4=124"]), {"fppt_cl": 80, "ipl": 124})
        for pairs in (["PL1=100", "spl=91"], ["pl4_cl=129", "ipl_cl=130"]):
            with self.assertRaises(core.PowerError):
                parse_pairs(pairs)
        with self.assertRaisesRegex(core.PowerError, "PL1 ≤ PL2"):
            core.plan_limits(state, {"spl": 151})
        with self.assertRaisesRegex(core.PowerError, "128 с"):
            core.plan_limits(state, {"tau": 129})
        with self.assertRaises(core.PowerError):
            core.plan_limits(state, {"fppt": 160})
        req = client.request(state, "limits", {"spl": 105, "sppt": 160, "tau": 32})
        core.execute(rig, req)
        self.assertEqual(rig.state().values()["tau"], 32)
        self.assertEqual([k for k, _ in rig.writes], ["ppt_pl1_tau", "ppt_pl2_sppt", "ppt_pl1_spl"])

    def test_cross_load_stages_and_apu_are_separate(self):
        rig = self.rig("amd-10", all_controls=True)
        state = rig.state()
        self.assertEqual(client.label_for("spl_cl", state.vendor)[1], "SPL CL")
        self.assertEqual(client.label_for("spl_cl", "Intel")[1], "PL1 CL")
        for wrong in ({"spl_cl": 60}, {"ipl_cl": 71}, {"sppt_cl": 79}, {"ipl": 90}):
            with self.assertRaises(core.PowerError):
                core.plan_limits(state, wrong)
        changes = {"spl": 55, "apu_spl": 60, "spl_cl": 62, "sppt_cl": 74, "cross": 75}
        core.execute(rig, client.request(state, "limits", changes))
        self.assertEqual(rig.state().values(), state.values() | changes)
        self.assertLess(rig.writes.index(("ppt_pl2_sppt_cl", "74")), rig.writes.index(("ppt_pl1_spl_cl", "62")))

    def test_attribute_detection_each_error_is_local(self):
        rig = self.rig(all_controls=True)
        (rig.native / "ppt_pl1_tau/current_value").unlink()
        (rig.native / "ppt_pl4_ipl/current_value").chmod(0o444)
        put(rig.native / "ppt_pl2_sppt_cl/type", "string")
        put(rig.native / "gpu_nv_bpl/min_value", 120)
        put(rig.native / "gpu_nv_cpu_boost/scalar_increment", 0)
        put(rig.native / "gpu_nv_ppab/current_value", 3)
        put(rig.native / "ppt_pl1_apu_spl/max_value", 65535)
        put(rig.native / "gpu_nv_ac_offset/current_value", "unknown")
        put(rig.native / "ppt_pl1_spl/default_value", "-1")
        state = rig.state()
        self.assertNotIn("tau", state.limits)
        for key in ("ipl", "sppt_cl", "bpl", "gpu_to_cpu", "boost", "apu_spl", "offset"):
            self.assertNotIn(key, state.values())
            self.assertTrue(state.limits[key].reason)
            with self.assertRaises(core.PowerError):
                core.plan_limits(state, {key: 55})
        self.assertNotIn("spl", defaults(state))
        core.execute(rig, client.request(state, "limits", {"spl": 61}))
        self.assertEqual(rig.writes, [("ppt_pl1_spl", "61")])

    def test_extra_guard_and_known_discrete_step(self):
        rig = self.rig("amd-8")
        path = rig.limit("ctgp", rig.native, (70, 55, 120, 1, 80))
        attr = rig.state().limits["ctgp"]
        self.assertEqual((attr.raw_step, attr.step, attr.source), (1, 5, "native"))
        self.assertFalse(attr.accepts(71))
        (path / "current_value").chmod(0o444)
        self.assertNotIn("ctgp", rig.state().values())
        (path / "current_value").chmod(0o644)
        rig.release = "7.2.0"
        self.assertFalse(rig.state().extra)
        self.assertNotIn("boost", rig.state().limits)
        self.assertEqual(rig.state().limits["ctgp"].step, 5)
        rig.release = "7.0.0"
        put(rig.dmi / "bios_version", "LPCN65WW")
        self.assertFalse(rig.state().extra)
        self.assertTrue(rig.state().limits["ctgp"].accepts(71))
        put(rig.dmi / "bios_version", "LPCN62WW")
        put(rig.dmi / "product_name", "82WS")
        self.assertFalse(rig.state().extra)
        self.assertTrue(rig.state().limits["ctgp"].accepts(71))

    def test_duplicate_and_disguised_controllers(self):
        rig = self.rig("intel-9")
        other = rig.native.parent.parent
        rig.limit("boost", other / "lenovo-wmi-other-debug/attributes")
        self.assertNotIn("boost", rig.state().limits)
        (rig.native / "gpu_nv_ctgp").symlink_to(rig.native / "ppt_pl1_spl")
        self.assertNotIn("ctgp", rig.state().limits)
        rig.limit("boost", other / "lenovo-wmi-other/attributes")
        with self.assertRaises(core.PowerError):
            rig.state()
        self.assertFalse(rig.writes)

    def test_capability_changes_during_auth(self):
        for change in ("controller", "range", "step", "readonly", "missing", "new", "bios", "choices"):
            with self.subTest(change=change):
                rig = self.rig("intel-9")
                req = client.request(rig.state(), "limits", {"spl": 60})
                path = rig.native / "ppt_pl2_sppt"
                if change == "controller":
                    rig.native.parent.rename(rig.native.parent.with_name("lenovo-wmi-other-5"))
                elif change == "range":
                    put(path / "max_value", 120)
                elif change == "step":
                    put(path / "scalar_increment", 5)
                elif change == "readonly":
                    (path / "current_value").chmod(0o444)
                elif change == "missing":
                    (path / "current_value").unlink()
                elif change == "new":
                    rig.limit("boost", rig.native)
                elif change == "bios":
                    put(rig.dmi / "bios_version", "N0CN35WW")
                else:
                    put(rig.dev / "choices", "balanced custom")
                with self.assertRaises(core.PowerError):
                    core.execute(rig, req)
                self.assertFalse(rig.writes)

    def test_profile_only_and_read_only(self):
        rig = self.rig("intel-9")
        rig.native.parent.rename(rig.root / "disabled")
        put(rig.dev / "profile", "balanced")
        put(rig.dev / "choices", "low-power balanced max-power")
        state = rig.state()
        self.assertEqual(state.choices, ("low-power", "balanced"))
        self.assertFalse(state.limits)
        self.assertFalse(state.editing)
        with self.assertRaises(core.PowerError):
            client.request(state, "profile", "custom")
        core.execute(rig, client.request(state, "profile", "low-power"))
        (rig.dev / "profile").chmod(0o444)
        with self.assertRaises(core.PowerError):
            client.request(rig.state(), "profile", "balanced")
        with self.assertRaises(core.PowerError):
            rig.switch(rig.state(), "balanced")

    def test_load_other_only_after_explicit_request(self):
        rig = self.rig("intel-9")
        disabled = rig.root / "disabled"
        rig.native.parent.rename(disabled)
        wmi = rig.root / "bus/wmi/devices"
        (wmi / core.OTHER).mkdir(parents=True)
        self.assertFalse(rig.state().can_connect())
        (wmi / core.CAPABILITIES).mkdir()
        with patch.object(core, "load_module", side_effect=lambda _: disabled.rename(rig.native.parent)) as loader:
            state = rig.state()
            self.assertTrue(state.can_load_other)
            self.assertTrue(state.can_connect())
            request = client.request(state, "load")
            loader.assert_not_called()
            core.execute(rig, request)
            loader.assert_called_once_with("lenovo_wmi_other")
        self.assertFalse(rig.state().can_connect())
        self.assertEqual(set(rig.state().limits), {"spl", "sppt"})
        self.assertFalse(rig.writes)

    def test_restore_when_new_attribute_write_fails(self):
        rig = self.rig("amd-10")
        before = rig.state()
        def fail(*_):
            if len(rig.writes) == 2:
                raise OSError("test")
        rig.after_write = fail
        with self.assertRaisesRegex(core.PowerError, "восстановлены"):
            core.execute(rig, client.request(before, "limits", {"spl_cl": 39, "bpl": 75}))
        self.assertEqual(before, rig.state())
        self.assertEqual(len(rig.writes), 4)
