"""A synthetic sysfs, confined to a temporary directory, never /sys."""
from pathlib import Path
import tempfile

from legion_power.core import ATTRS, Hardware

# current, min, max, step, default
DATA = {
    "spl": (60, 50, 115, 1, 70), "sppt": (60, 60, 130, 1, 85),
    "fppt": (70, 70, 150, 1, 102), "cross": (45, 30, 105, 1, 55),
    "ctgp": (65, 55, 120, 5, 80), "boost": (0, 0, 25, 5, 0),
    "gpu_to_cpu": (0, 0, 15, 5, 0), "offset": (55, 15, 80, 1, 55),
}


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(text) + "\n")


class Rig(Hardware):
    def __init__(self, mode="custom", extra=True, connected=True, vendor="AuthenticAMD"):
        self.tmp = tempfile.TemporaryDirectory()
        put(Path(self.tmp.name) / "proc/cpuinfo", f"vendor_id  : {vendor}")
        super().__init__(Path(self.tmp.name), release="7.0.0-test")
        put(self.dmi / "product_name", "82WM")
        put(self.dmi / "sys_vendor", "LENOVO")
        put(self.dmi / "product_version", "Legion R9000P ARX8")
        put(self.dmi / "bios_version", "LPCN62WW")
        self.adapter = self.root / "class/power_supply/ADP0"
        put(self.adapter / "type", "Mains")
        put(self.adapter / "online", int(connected))
        self.dev = self.root / "class/platform-profile/platform-profile-7"
        put(self.dev / "name", "lenovo-wmi-gamezone")
        put(self.dev / "choices", "low-power balanced performance max-power custom")
        put(self.dev / "profile", mode)
        self.native = self.root / "class/firmware-attributes/lenovo-wmi-other-2/attributes"
        for key in DATA:
            if key in ("spl", "sppt", "fppt"):
                self.limit(key, self.native)
            elif extra:
                self.limit(key, self.extra)
        self.writes = []
        self.after_write = lambda *_: None

    def limit(self, key, folder, data=None):
        directory = folder / ATTRS[key]
        put(directory / "type", "integer")
        for field, value in zip(("current_value", "min_value", "max_value",
                                 "scalar_increment", "default_value"), data or DATA[key]):
            put(directory / field, value)
        return directory

    def write(self, path, value):
        assert path.is_relative_to(self.root)
        self.writes.append((path.parent.name, value))
        put(path, value)
        self.after_write(path, value)

    def close(self):
        self.tmp.cleanup()
