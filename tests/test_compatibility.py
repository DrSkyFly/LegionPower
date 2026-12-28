from pathlib import Path
import runpy
import unittest

from legion_power import core
from tests.hardware_fixture import Rig, put


check = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/check-compat"))


class CompatibilityTest(unittest.TestCase):
    def report(self, rig, kernel="7.3.11"):
        before = {p: p.read_bytes() for p in rig.root.rglob("*") if p.is_file()}
        text = "\n".join(check["hardware"](rig, kernel, rig.root / "modules"))
        self.assertEqual(rig.writes, [])
        self.assertEqual(before, {p: p.read_bytes() for p in rig.root.rglob("*") if p.is_file()})
        return text

    def make(self, **args):
        rig = Rig(**args)
        self.addCleanup(rig.close)
        for driver in ("lenovo_wmi_gamezone", "lenovo_wmi_other"):
            (rig.root / "module" / driver).mkdir(parents=True)
        return rig

    def test_eligibility_distinguishes_legacy_and_universal(self):
        rig = self.make(extra=False)
        self.assertIn("предусмотрен", self.report(rig, "7.0.0-56-generic"))
        self.assertIn("предусмотрен", self.report(rig, "7.1.1"))
        self.assertIn("не подходит", self.report(rig, "6.16.0"))
        put(rig.dmi / "bios_version", "LPCN65WW")
        self.assertIn("предусмотрен", self.report(rig, "7.0.0-56-generic"))
        put(rig.dmi / "product_version", "Legion 5 16ACH6H")
        self.assertIn("не подходит", self.report(rig, "7.0.0-56-generic"))

    def test_extra_and_native_sources(self):
        text = self.report(self.make(), "7.0.0-56-generic")
        self.assertEqual(text.count("· DKMS ·"), 5)
        self.assertEqual(text.count("· ядро ·"), 3)
        self.assertIn("0 Вт · 0–25, шаг 5 Вт · DKMS · редактор доступен", text)

    def test_module_diagnostics_distinguish_missing_bus_package_and_loaded(self):
        rig = self.make(extra=False)
        self.assertIn("CAP01", self.report(rig))
        for i, guid in enumerate((core.GAMEZONE, core.OTHER, core.CAPABILITIES)):
            (rig.root / "bus/wmi/devices" / f"{guid}-{i}").mkdir(parents=True)
        self.assertIn("со страницы релизов", self.report(rig))
        put(rig.package, "Version: 0.5.0")
        self.assertIn("legion-power driver", self.report(rig))
        put(rig.extra / "abi_version", 1)
        put(rig.root / "module/legion_power_extra/version", "0.5.0")
        self.assertIn("legion-power-extra 0.5.0", self.report(rig))

    def test_platform_names_do_not_include_pci_ids_or_serial(self):
        rig = self.make()
        cpu = rig.root / "cpuinfo"
        put(cpu, "vendor_id   : GenuineIntel\nSerial : PRIVATE")
        for index, (code, vendor) in enumerate((("0x030000", "0x8086"), ("0x030200", "0x10de"),
                                                 ("0x0c0000", "0x1002"), ("0x030000", "PRIVATE"))):
            device = rig.root / "bus/pci/devices" / str(index)
            put(device / "class", code)
            put(device / "vendor", vendor)
        self.assertEqual(check["platform_names"](rig.root, cpu),
                         "CPU — Intel · видимые видеокарты — Intel, NVIDIA")

    def test_intel_native_partial(self):
        rig = self.make(extra=False)
        put(rig.dmi / "product_name", "82WK")
        put(rig.dmi / "bios_version", "KWCN54WW")
        rig.limit("ctgp", rig.native)
        text = self.report(rig)
        self.assertIn("82WK", text)
        self.assertIn("ctgp", text)
        self.assertNotIn("boost", text)
        self.assertEqual(text.count("· ядро ·"), 4)
        self.assertIn("предусмотрен", text)

    def test_native_all_and_invalid_step(self):
        rig = self.make(extra=False)
        for key in core.EXTRA_KEYS.difference(core.THERMAL):
            rig.limit(key, rig.native)
        self.assertEqual(self.report(rig).count("редактор доступен"), 8)
        put(rig.native / "gpu_nv_ctgp" / "scalar_increment", 0)
        self.assertEqual(self.report(rig).count("редактор доступен"), 7)

    def test_no_custom_or_ac(self):
        for rig in (self.make(connected=False), self.make(mode="balanced")):
            self.assertNotIn("редактор доступен", self.report(rig))
        rig = self.make()
        put(rig.dev / "choices", "low-power balanced performance")
        self.assertNotIn("редактор доступен", self.report(rig))

    def test_gamezone_unloaded_or_absent(self):
        rig = self.make(extra=False)
        (rig.root / "module/lenovo_wmi_gamezone").rmdir()
        put(rig.dev / "name", "other-device")
        text = self.report(rig, "6.12.0")
        self.assertIn("интерфейс WMI не виден", text)
        self.assertNotIn("редактор доступен", text)
        (rig.root / "bus/wmi/devices" / core.GAMEZONE).mkdir(parents=True)
        put(rig.root / "modules/kernel/drivers/platform/x86/lenovo/lenovo-wmi-gamezone.ko.xz", "")
        self.assertIn("модуль не загружен", self.report(rig))

    def test_no_unfiltered_dmi_or_profile_text(self):
        rig = self.make(mode="PRIVATE")
        for name in ("product_name", "product_version", "bios_version", "product_serial", "product_uuid"):
            put(rig.dmi / name, "PRIVATE")
        self.assertNotIn("PRIVATE", self.report(rig))
        put(rig.dmi / "sys_vendor", "OTHER")
        self.assertIn("Lenovo не обнаружено", self.report(rig))
