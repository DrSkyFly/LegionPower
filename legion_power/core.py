#!/usr/bin/python3 -I
"""Lenovo platform profiles and power limits. Also the one-shot Polkit helper.

Privileged execution uses only the standard library, fixed sysfs roots and an
allowlist. No configuration files, application imports or user-supplied paths.
"""
from __future__ import annotations

import fcntl
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

if __name__ == "__main__":
    # The privileged process never imports the application or reads settings.
    # Its optional English flag changes messages only.
    def _text(ru, en):
        return en if sys.argv[1:] == ["--request-en"] else ru
else:
    from . import i18n

    def _text(ru, en):
        return en if i18n.language == "en" else ru

# Extreme is deliberately absent. LPCN systems have reports of hard power-off.
MODES = {"low-power": "Тихий", "balanced": "Баланс",
         "performance": "Производительность", "custom": "Custom"}
NEED_AC = {"performance", "custom"}
STANDARD = {"low-power": "profile_low_power", "balanced": "profile_balanced",
            "performance": "profile_performance"}
# Fixed allowlist of power controls, in the order used when lowering limits.
# Vendor, generation and DMI marketing names never select registers or ranges.
ATTRS = {
    "spl": "ppt_pl1_spl", "sppt": "ppt_pl2_sppt", "fppt": "ppt_pl3_fppt",
    "ipl": "ppt_pl4_ipl", "apu_spl": "ppt_pl1_apu_spl", "tau": "ppt_pl1_tau",
    "cross": "ppt_cpu_cl", "spl_cl": "ppt_pl1_spl_cl", "sppt_cl": "ppt_pl2_sppt_cl",
    "fppt_cl": "ppt_pl3_fppt_cl", "ipl_cl": "ppt_pl4_ipl_cl",
    "ctgp": "gpu_nv_ctgp", "boost": "gpu_nv_ppab", "gpu_to_cpu": "gpu_nv_cpu_boost",
    "offset": "gpu_nv_ac_offset", "bpl": "gpu_nv_bpl",
    "cpu_temp": "cpu_temp", "gpu_temp": "gpu_temp",
}
CPU_STAGES = ("spl", "sppt", "fppt", "ipl")
CROSS_STAGES = ("spl_cl", "sppt_cl", "fppt_cl", "ipl_cl")
CPU = (*CPU_STAGES, "apu_spl", "tau")
CROSS = ("cross", *CROSS_STAGES)
GPU = ("ctgp", "boost", "gpu_to_cpu", "offset", "bpl")
THERMAL = ("cpu_temp", "gpu_temp")
EXTRA_KEYS = frozenset(("cross", "ctgp", "boost", "gpu_to_cpu", "offset", *THERMAL))
EXTRA_PROFILES = EXTRA_KEYS.union(("spl", "sppt", "fppt"))
INTEL_NAMES = {"spl": "pl1", "sppt": "pl2", "fppt": "pl3", "ipl": "pl4"}
INTEL_NAMES.update({key + "_cl": name + "_cl" for key, name in INTEL_NAMES.items()})
GAMEZONE = "887B54E3-DDDC-4B2C-8B88-68A26A8835D0"
OTHER = "DC2A8805-3A8C-41BA-A6F7-092E0089CD3B"
CAPABILITIES = "7A8F5407-CB67-4D6E-B547-39B3BE018154"
READY = b"legion-power/1 ready\n"
MAX_REQUEST = 4096


def unit(key: str) -> str:
    return "°C" if key in THERMAL else _text("с", "s") if key == "tau" else _text("Вт", "W")


def json_unit(key: str) -> str:
    return "C" if key in THERMAL else "s" if key == "tau" else "W"


def cpu_vendor(cpuinfo: Path) -> str:
    try:
        with cpuinfo.open(encoding="ascii", errors="ignore") as stream:
            for line in stream:
                field, _, value = line.partition(":")
                if field.strip() == "vendor_id":
                    return {"AuthenticAMD": "AMD", "GenuineIntel": "Intel"}.get(value.strip(), "")
    except OSError:
        pass
    return ""


def generation(product: str) -> int | None:
    # 16ARX8H, R9000P ARX8, 16AHP9, 15IAX10, 16AFR10H, etc.
    product = product.replace("_", " ")
    legion = re.search(r"\bLegion\b", product, re.IGNORECASE | re.ASCII)
    if not legion or re.search(r"\bGo\b", product[legion.end():], re.IGNORECASE | re.ASCII):
        return None
    found = re.search(r"\b(?:Gen\s*|(?:\d{2})?[AI][A-Z]{2,3})(10|[89])(?:[A-Z]{1,2})?\b",
                      product[legion.end():], flags=re.IGNORECASE | re.ASCII)
    return int(found[1]) if found else None


class PowerError(Exception):
    """Expected hardware, validation, or permission error."""


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def optional(path: Path) -> str:
    try:
        return read(path)
    except (OSError, UnicodeError):
        return ""


def integer(path: Path) -> int | None:
    try:
        return int(optional(path))
    except ValueError:
        return None


@dataclass(frozen=True)
class Limit:
    path: Path
    value: int | None
    low: int | None
    high: int | None
    step: int | None
    default: int | None
    writable: bool
    raw_step: int | None = None
    # A preset is read from the BIOS table for the selected standard mode.
    # It must never be treated as an editable Custom value.
    preset: bool = False

    @property
    def source(self) -> str:
        return "extra" if self.path.parent.name == "legion_power_extra" else "native"

    def valid_bounds(self) -> bool:
        if self.low is None or self.high is None:
            return False
        if self.path.name in THERMAL:
            return 0 < self.low < self.high <= 125
        return 0 <= self.low < self.high <= 500

    @property
    def reason(self) -> str:
        if self.value is None:
            return _text("Не удалось прочитать текущее значение.", "Could not read the current value.")
        if self.preset:
            return _text("Штатное значение профиля из таблицы BIOS.",
                         "Default value for this profile from the BIOS table.")
        if not self.writable:
            return _text("Драйвер не разрешает запись целого числа.", "The driver does not allow integer writes.")
        if not self.valid_bounds():
            return _text("Драйвер не сообщил допустимый диапазон.", "The driver did not provide a valid range.")
        if self.step is None or not 0 < self.step <= self.high - self.low:
            return _text("Драйвер не сообщил допустимый шаг.", "The driver did not provide a valid step.")
        if not self.accepts(self.value):
            return _text("Текущее значение не соответствует диапазону или шагу.",
                         "The current value falls outside the range or does not match the step.")
        return ""

    def accepts(self, n: object) -> bool:
        return (not self.preset and type(n) is int and self.valid_bounds() and self.step is not None
                and 0 < self.step <= self.high - self.low
                and self.low <= n <= self.high and (n - self.low) % self.step == 0)

    @property
    def editable(self) -> bool:
        return self.writable and self.accepts(self.value)


@dataclass(frozen=True)
class State:
    model: str
    product: str
    bios: str
    ac: bool | None
    mode: str
    choices: tuple[str, ...]
    device: Path | None
    limits: dict[str, Limit]
    can_load: bool = False
    extra: bool = False
    vendor: str = ""
    can_load_other: bool = False
    can_load_extra: bool = False
    profile_writable: bool = True
    simulated: bool = False
    extra_version: str = ""
    # Presets are read-only sources for the editor. Fan policy is a separate
    # operation and never a member of the power limits or saved snapshots.
    presets: dict[str, dict[str, int]] = field(default_factory=dict)
    fan_full_speed: bool | None = None

    @property
    def generation(self) -> int | None:
        return generation(self.product)

    @property
    def editing(self) -> bool:
        return bool(self.device and self.mode == "custom" and "custom" in self.choices
                    and self.ac is True)

    def layout(self) -> dict:
        # Privileged requests never provide paths. Compare this description to
        # newly discovered devices and bounds after authorization and each write.
        return {"model": self.model, "bios": self.bios, "device": self.device.name if self.device else None,
                "ac": self.ac, "simulated": self.simulated, "extra_version": self.extra_version,
                "extra": self.extra, "can_load_extra": self.can_load_extra,
                "profiles": list(self.choices), "profile_writable": self.profile_writable,
                "limits": {k: [v.source, v.path.parent.parent.name, v.low, v.high, v.step,
                               v.raw_step, v.default, v.writable, v.preset,
                               None if v.editable or self.mode in STANDARD else v.value]
                           for k, v in self.limits.items()}}

    def can_connect(self) -> bool:
        return not self.simulated and (self.can_load or self.can_load_other or self.can_load_extra)

    def values(self) -> dict[str, int]:
        return {k: v.value for k, v in self.limits.items() if v.editable}

    def cpu_ladders(self) -> tuple[tuple[str, ...], ...]:
        """Only stages with valid readings participate, including read-only ones."""
        return tuple(tuple(k for k in group if k in self.limits
                           and self.limits[k].accepts(self.limits[k].value))
                     for group in (CPU_STAGES, CROSS_STAGES))


def root_writable(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and bool(path.stat().st_mode & 0o200)
    except OSError:
        return False


def legacy_extra(model: str, bios: str, release: str) -> bool:
    return model == "82WM" and bios == "LPCN62WW" and release.startswith("7.0.")


def extra_supported(model: str, bios: str, release: str, product: str) -> bool:
    """Eligibility only. Capability data and GET decide actual support."""
    kernel = re.match(r"^(6\.(?:1[7-9]|[2-9][0-9])|7\.[0-9]+)(?:[.-]|$)", release)
    return bool(kernel and ((model == "82WM" and bios == "LPCN62WW") or generation(product)))


class Hardware:
    def __init__(self, root: Path = Path("/sys"), *, release: str | None = None):
        self.root = root
        self.dmi = root / "class/dmi/id"
        self.extra = root / "kernel/legion_power_extra"
        self.package = (Path("/") if root == Path("/sys") else root) / "usr/share/legion-power/extra-dkms"
        self.release = release or os.uname().release
        self.vendor = cpu_vendor(Path("/proc/cpuinfo") if root == Path("/sys") else root / "proc/cpuinfo")

    def on_ac(self) -> bool | None:
        # A USB port feeding a peripheral must not be mistaken for an adapter.
        adapters = [integer(d / "online") for d in (self.root / "class/power_supply").glob("*")
                    if optional(d / "type") == "Mains"]
        if 1 in adapters:
            return True
        return False if 0 in adapters else None

    def device(self) -> Path | None:
        matches = [d for d in (self.root / "class/platform-profile").glob("platform-profile-*")
                   if optional(d / "name") == "lenovo-wmi-gamezone"]
        if len(matches) > 1:
            raise PowerError(_text("Найдено несколько устройств Lenovo GameZone. Запись отключена.",
                                   "Multiple Lenovo GameZone devices found. Writing is disabled."))
        return matches[0] if matches else None

    def native_attributes(self) -> Path | None:
        base = self.root / "class/firmware-attributes"
        native = [p / "attributes" for p in base.glob("lenovo-wmi-other*")
                  if re.fullmatch(r"lenovo-wmi-other(?:-[0-9]+)?", p.name)]
        if len(native) > 1:
            raise PowerError(_text("Найдено несколько контроллеров Lenovo. Запись отключена.",
                                   "Multiple Lenovo controllers found. Writing is disabled."))
        return native[0] if native else None

    def product(self) -> str:
        # Regional DMI variants sometimes put the platform code in family.
        version = optional(self.dmi / "product_version")
        for value in (version, optional(self.dmi / "product_family"), optional(self.dmi / "product_name")):
            if generation(value):
                return value
        return version

    def legacy_board(self) -> bool:
        return legacy_extra(optional(self.dmi / "product_name"), optional(self.dmi / "bios_version"), self.release)

    def supports_extra(self) -> bool:
        return extra_supported(optional(self.dmi / "product_name"), optional(self.dmi / "bios_version"),
                               self.release, self.product())

    def extra_abi(self) -> int | None:
        if not self.extra.is_dir() or self.extra.is_symlink():
            return None
        marker = self.extra / "abi_version"
        if marker.is_symlink():
            return None
        if marker.exists():
            return 1 if optional(marker) == "1" and self.supports_extra() else None
        # The old 0.1–0.4 modules had no ABI file. Never extend their scope.
        version = optional(self.root / "module/legion_power_extra/version")
        if self.legacy_board() and (not version or re.fullmatch(r"0\.[1-4]\.\d+", version)):
            return 0
        return None

    def extra_enabled(self) -> bool:
        return self.extra_abi() is not None

    def wmi_device(self, guid: str) -> Path | None:
        # With CONFIG_ACPI_WMI_LEGACY_DEVICE_NAMES=n even the first device
        # is named GUID-<bus id>. The number is not a per-GUID instance.
        bus = self.root / "bus/wmi/devices"
        matches = [p for p in bus.glob(guid + "*")
                   if re.fullmatch(re.escape(guid) + r"(?:-[0-9]+)?", p.name) and p.is_dir()]
        return matches[0] if len(matches) == 1 else None

    def can_load_extension(self, devices: tuple[Path | None, ...]) -> bool:
        if (self.extra.exists() or (self.root / "module/legion_power_extra").exists()
                or not self.package.is_file() or self.package.is_symlink()
                or not all(devices)):
            return False
        marker = optional(self.package)
        if "Version: 0.5.0" in marker.splitlines():
            return self.supports_extra()
        return self.legacy_board() and bool(re.search(r"^Version: 0\.[1-4]\.\d+$", marker, re.M))

    def presets(self, choices, limits) -> dict[str, dict[str, int]]:
        """Only explicit per-profile values, never an inactive mode's current_value."""
        abi = self.extra_abi()
        result = {}
        for mode, filename in STANDARD.items():
            if mode not in choices:
                continue
            values = {}
            for key, limit in limits.items():
                if not limit.editable:
                    continue
                directory = (self.extra / ATTRS[key] if abi == 1 or (abi == 0 and key in EXTRA_PROFILES)
                             else limit.path)
                path = directory / filename
                if directory.is_symlink() or path.is_symlink() or not path.is_file():
                    continue
                value = integer(path)
                if limit.accepts(value):
                    values[key] = value
            if values:
                result[mode] = values
        return result

    def fan_mode(self) -> bool | None:
        path = self.extra / "fan_full_speed"
        if not self.legacy_board() or not self.extra_enabled() or not root_writable(path):
            return None
        return {"0": False, "1": True}.get(optional(path))

    def limits(self, mode: str) -> dict[str, Limit]:
        native = self.native_attributes()
        abi = self.extra_abi()
        lpcn62 = (optional(self.dmi / "product_name") == "82WM"
                  and optional(self.dmi / "bios_version") == "LPCN62WW")
        result = {}
        for key, name in ATTRS.items():
            if mode in STANDARD:
                # Modeless GET can expose Custom even after Fn+Q. Only a
                # mode-specific capability is proof of a factory preset.
                directory = self.extra / name
                preset = directory / STANDARD[mode]
                if (abi == 1 or (abi == 0 and key in EXTRA_PROFILES)) and not directory.is_symlink():
                    if not preset.is_symlink() and preset.is_file():
                        value = integer(preset)
                        if value is not None and (0 < value <= 125 if key in THERMAL else 0 <= value <= 500):
                            result[key] = Limit(directory, value, None, None, None, None, False, preset=True)
                            continue
                if lpcn62 or not native or not (native / name).is_dir():
                    continue
            # Start with the kernel interface. A read-only native control
            # cannot become writable by connecting a companion driver.
            if native and (native / name).is_dir():
                path = native / name
            elif ((abi == 1 or (abi == 0 and key in EXTRA_KEYS))
                  and (self.extra / name).is_dir() and mode == "custom"):
                path = self.extra / name
            else:
                continue
            current = path / "current_value"
            if path.is_symlink() or current.is_symlink() or not current.is_file():
                continue
            if mode in STANDARD:
                # The native range/default files describe Custom, not this mode.
                value = integer(current)
                if value is not None and (0 < value <= 125 if key in THERMAL else 0 <= value <= 500):
                    result[key] = Limit(path, value, None, None, None, None, False)
                continue
            low, high = integer(path / "min_value"), integer(path / "max_value")
            raw_step = step = integer(path / "scalar_increment")
            # On this exact BIOS the WQAA discrete list overrides the WQA8
            # scalar of 1. Never transplant its 5 W grid to another machine.
            if lpcn62 and key in ("ctgp", "boost", "gpu_to_cpu") and step == 1:
                step = 5 if low is not None and low % 5 == 0 else None
            value = integer(current)
            writable = root_writable(current) and optional(path / "type") == "integer"
            if abi == 1 and value is None:
                # Some older kernels create directories for absent parameters.
                continue
            extra = self.extra / name
            legacy_cpu = (abi == 1 and mode == "custom" and path != extra and value == 0
                          and key in ("spl", "sppt", "fppt") and self.release.startswith("6."))
            if legacy_cpu and (low is None or high is None or step is None):
                # Linux 6.18 publishes empty placeholders for missing stages.
                continue
            if (abi == 1 and mode == "custom" and not extra.is_symlink()
                    and not (extra / "current_value").is_symlink() and (extra / "current_value").is_file()):
                # A native file may be 0644 even when CAP01 has no SET flag.
                # A generic step of 1 can also hide a discrete firmware table.
                # Keep the native path and only narrow its allowed writes.
                if path != extra:
                    check = integer(extra / "current_value")
                    lo, hi = integer(extra / "min_value"), integer(extra / "max_value")
                    inc = integer(extra / "scalar_increment")
                    # The 6.x driver may issue an unsupported mode-specific GET
                    # and return zero below a nonzero CPU minimum. Allow the
                    # companion path only with identical, validated metadata.
                    if (legacy_cpu and writable and low > 0 and (low, high, step) == (lo, hi, inc)
                            and check is not None and low <= check <= high
                            and root_writable(extra / "current_value") and optional(extra / "type") == "integer"):
                        path, value = extra, check
                    if (check == value and None not in (low, high, step, lo, hi, inc)
                            and low <= lo < hi <= high and inc >= step > 0
                            and not (lo - low) % step and not inc % step):
                        low, high, step = lo, hi, inc
                    else:
                        writable = False
                ready = extra / "write_ready"
                writable = writable and not ready.is_symlink() and optional(ready) == "1"
            result[key] = Limit(path, value, low, high, step,
                                integer(path / "default_value"), writable, raw_step)
        return result

    def state(self) -> State:
        if optional(self.dmi / "sys_vendor").upper() != "LENOVO":
            raise PowerError(_text("Устройство Lenovo не обнаружено.", "No Lenovo device found."))
        dev = self.device()
        mode = optional(dev / "profile") if dev else ""
        choices = optional(dev / "choices").split() if dev else []
        ac = self.on_ac()
        limits = self.limits(mode)
        custom = mode == "custom" and mode in choices
        presets = self.presets(choices, limits) if custom else {}
        fan = self.fan_mode() if custom else None
        if dev and mode != optional(dev / "profile"):
            raise PowerError(_text("Профиль изменился во время чтения. Обновите показания.",
                                   "The profile changed while reading. Refresh the values."))
        gamezone, other, caps = (self.wmi_device(g) for g in (GAMEZONE, OTHER, CAPABILITIES))
        load_other = (self.native_attributes() is None and other is not None
                      and caps is not None and not (other / "driver").exists()
                      and not (self.root / "module/lenovo_wmi_other").is_dir())
        extra = self.extra_enabled()
        version = optional(self.root / "module/legion_power_extra/version") if extra else ""
        return State(optional(self.dmi / "product_name"), self.product(),
                     optional(self.dmi / "bios_version"), ac, mode,
                     tuple(m for m in MODES if m in choices), dev, limits,
                     can_load=not dev and gamezone is not None and not (gamezone / "driver").exists(),
                     extra=extra, extra_version=version if re.fullmatch(r"\d+\.\d+\.\d+", version) else "",
                     vendor=self.vendor, can_load_other=load_other,
                     can_load_extra=not extra and self.can_load_extension((gamezone, other, caps)),
                     profile_writable=bool(dev and root_writable(dev / "profile")),
                     presets=presets, fan_full_speed=fan)

    def write(self, path: Path, value: str) -> None:
        data = (value + "\n").encode("ascii")
        fd = os.open(path, os.O_WRONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            if os.write(fd, data) != len(data):
                raise PowerError(_text("Неполная запись в sysfs.", "Incomplete write to sysfs."))
        finally:
            os.close(fd)

    def verify(self, path: Path, expected: str) -> None:
        for retry in range(8):
            if retry:
                time.sleep(0.08)
            if optional(path) == expected:
                return
        raise PowerError(_text("Прошивка не подтвердила значение {0} для {1}.",
                               "The firmware did not confirm {0} for {1}.").format(expected, path.parent.name))

    def require_custom(self, device: Path) -> None:
        if self.on_ac() is not True:
            raise PowerError(_text("Для настройки мощности подключите блок питания.",
                                   "Connect the AC adapter to adjust power limits."))
        if self.device() != device or optional(device / "profile") != "custom":
            raise PowerError(_text("Сначала включите профиль Custom.", "Switch to Custom first."))

    def switch(self, state: State, target: str) -> None:
        if not state.device or not state.profile_writable or target not in state.choices or target not in MODES:
            raise PowerError(_text("Профиль не поддерживается.", "This profile is not supported."))
        if target in NEED_AC and self.on_ac() is not True:
            raise PowerError(_text("Для этого профиля подключите блок питания.",
                                   "Connect the AC adapter to use this profile."))
        path = state.device / "profile"
        if (not state.mode or optional(path) != state.mode or self.device() != state.device
                or not root_writable(path) or target not in optional(state.device / "choices").split()):
            raise PowerError(_text("Профиль изменился. Обновите показания.",
                                   "The profile changed. Refresh the values."))
        if state.mode != target:
            self.write(path, target)
            self.verify(path, target)
            time.sleep(0.25)
            if optional(path) != target:
                raise PowerError(_text("После переключения профиль снова изменился. Проверьте службы питания.",
                                       "The profile changed again after switching. Check the power management services."))

    def set_fan_mode(self, state: State, enabled: bool) -> None:
        check_fan_request(state, enabled)
        self.require_custom(state.device)
        if self.fan_mode() is not state.fan_full_speed:
            raise PowerError(_text("Режим вентиляторов изменился. Обновите показания.",
                                   "Fan mode changed. Refresh the readings."))
        path = self.extra / "fan_full_speed"
        target = "1" if enabled else "0"
        self.write(path, target)
        self.verify(path, target)
        after = self.state()
        if (after.fan_full_speed is not enabled or after.mode != state.mode or
                after.layout() != state.layout() or after.values() != state.values()):
            raise PowerError(_text("Проверьте режим вентиляторов, профиль и лимиты. Данные изменились.",
                                   "Readings changed. Check the fan mode, profile and limits."))

    def probe_fans(self, state: State) -> None:
        """One authorization, one lock and a fixed interval, even if the client exits."""
        check_fan_request(state, True)
        if self.fan_mode() is not False:
            raise PowerError(_text("Для проверки нужен автоматический режим.",
                                   "The test requires automatic fan control."))
        blocked = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGHUP, signal.SIGTERM})
        try:
            try:
                self.set_fan_mode(state, True)
                time.sleep(6)
            finally:
                # Restore only this flag. A failed write may have taken effect.
                self.require_custom(state.device)
                if self.fan_mode() is not False:
                    path = self.extra / "fan_full_speed"
                    self.write(path, "0")
                    self.verify(path, "0")
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
        if self.state() != state:
            raise PowerError(_text("После проверки изменились показания Custom. Проверьте режим вентиляторов.",
                                   "Custom readings changed after the test. Check the fan mode."))

    def apply(self, state: State, changes: dict[str, int], *, probe=False) -> None:
        plan = plan_limits(state, changes)
        if not plan:
            return
        if probe:
            key = next(iter(plan))
            limit = state.limits[key]
            if len(plan) != 1 or key in THERMAL or key == "tau" or plan[key] != limit.value - limit.step:
                raise PowerError(_text("Для теста можно только снизить один лимит на один шаг.",
                                       "The test can only lower one limit by one step."))
        expected = state.values()
        attempted = []
        failure = None
        try:
            for key, target in plan.items():
                current = self.state()
                if current.layout() != state.layout() or current.values() != expected:
                    raise PowerError(_text("Значения изменились. Обновите показания.",
                                           "The values changed. Refresh them before continuing."))
                limit = current.limits[key]
                if limit.path != state.limits[key].path or not limit.accepts(target):
                    raise PowerError(_text("Изменились допустимые значения.", "The allowed values changed."))
                self.require_custom(state.device)
                path = limit.path / "current_value"
                attempted.append(key)
                self.write(path, str(target))
                self.verify(path, str(target))
                expected[key] = target
            time.sleep(0.25)
            self.require_custom(state.device)
            final = self.state()
            if not final.editing or final.layout() != state.layout() or final.values() != expected:
                raise PowerError(_text("Прошивка изменила один из лимитов.",
                                       "The firmware changed one of the limits."))
        except (OSError, PowerError) as exc:
            failure = exc
        finally:
            # Even an error after a partially successful write needs readback.
            if (failure or probe or sys.exc_info()[0] is not None) and attempted:
                self.restore(state, plan, attempted, failure)
        if failure:
            suffix = _text(" Исходные лимиты восстановлены.", " The original limits were restored.") if attempted else ""
            raise PowerError(f"{failure}{suffix}") from failure

    def restore(self, state: State, plan: dict[str, int], attempted: list[str], failure) -> None:
        errors = []
        for key in reversed(attempted):
            original = state.limits[key]
            try:
                self.require_custom(state.device)
                current = self.state()
                now = current.limits.get(key)
                if (not now or now.path != original.path or current.model != state.model
                        or current.bios != state.bios or not current.editing
                        or current.layout()["limits"][key] != state.layout()["limits"][key]):
                    raise PowerError(_text("Устройство изменилось.", "The device changed."))
                if now.value == original.value:
                    continue
                # Never overwrite an unrelated Fn+Q or external change.
                if now.value != plan[key] or not now.editable or not now.accepts(original.value):
                    raise PowerError(_text("Неожиданное значение при возврате.",
                                           "Unexpected value during rollback."))
                plan_limits(current, {key: original.value})
                path = original.path / "current_value"
                self.write(path, str(original.value))
                self.verify(path, str(original.value))
            except (OSError, PowerError) as exc:
                errors.append(f"{key} — {exc}")
        try:
            self.require_custom(state.device)
            final = self.state()
            if final.layout() != state.layout() or final.values() != state.values():
                errors.append(_text("лимиты отличаются от исходных", "limits differ from the original values"))
        except (OSError, PowerError) as exc:
            errors.append(str(exc))
        if errors:
            prefix = f"{failure} " if failure else ""
            raise PowerError(prefix + _text("Не удалось подтвердить возврат. Проверьте питание и Custom. ",
                                            "Could not verify the rollback. Check AC power and the Custom profile. ")
                             + " / ".join(errors))


def check_fan_request(state: State, enabled: bool) -> None:
    if type(enabled) is not bool or type(state.fan_full_speed) is not bool:
        raise PowerError(_text("Управление вентиляторами недоступно.", "Fan control is unavailable."))
    if not state.editing:
        raise PowerError(_text("Для управления вентиляторами подключите питание и выберите Custom.",
                               "Connect AC power and select Custom to control the fans."))
    if state.fan_full_speed is enabled:
        raise PowerError(_text("Этот режим вентиляторов уже включён.", "This fan mode is already active."))


def plan_limits(state: State, changes: dict[str, int]) -> dict[str, int]:
    if not state.device or state.mode != "custom" or "custom" not in state.choices:
        raise PowerError(_text("Сначала включите профиль Custom.", "Switch to Custom first."))
    if state.ac is not True:
        raise PowerError(_text("Подключите блок питания.", "Connect the AC adapter."))
    if type(changes) is not dict or not changes:
        raise PowerError(_text("Не указаны лимиты для изменения.", "No limits specified."))
    before = state.values()
    for key, n in changes.items():
        limit = state.limits.get(key)
        if key not in ATTRS or not limit or not limit.editable:
            raise PowerError(_text("Недоступный параметр {0}.", "Setting {0} is unavailable.").format(key))
        if not limit.accepts(n):
            raise PowerError(_text("{0} допускает {1}–{2} {3}, шаг {4} {5}.",
                                   "{0} accepts {1}–{2} {3} in steps of {4} {5}.").format(key.upper(), limit.low, limit.high, unit(key), limit.step, unit(key)))
    after = before | changes
    # Check only the available stages of the same ladder. APU and Tau have
    # different semantics. The standalone cross-load limit is not a PL stage.
    for visible in state.cpu_ladders():
        if not changes.keys() & set(visible):
            continue
        values = [after.get(k, state.limits[k].value) for k in visible]
        if values != sorted(values):
            names = [INTEL_NAMES[k] if state.vendor == "Intel" else k for k in visible]
            raise PowerError(_text("Проверьте порядок лимитов CPU. Требуется ",
                                   "Check the CPU limit order. Required order is ") +
                             " ≤ ".join(k.upper() for k in names) + ".")
    order = [k for k in ATTRS if k in changes]
    order = [k for k in order if after[k] < before[k]] + [
        k for k in reversed(order) if after[k] > before[k]]
    return {key: changes[key] for key in order}


def check_baseline(state: State, request: dict) -> None:
    if (request.get("mode") != state.mode or request.get("model") != state.model
            or request.get("layout") != state.layout()):
        raise PowerError(_text("Профиль или устройство изменились. Обновите показания.",
                               "The profile or device changed. Refresh the values."))
    old = request.get("before")
    if type(old) is not dict or any(type(v) is not int for v in old.values()) or old != state.values():
        raise PowerError(_text("Лимиты изменились с момента чтения. Обновите показания.",
                               "The limits changed since the last read. Refresh the values."))


def execute(hw: Hardware, request: dict) -> None:
    if type(request) is not dict or set(request) != {"operation", "model", "mode", "before", "layout", "data"}:
        raise PowerError(_text("Недопустимый формат запроса.", "Invalid request format."))
    state = hw.state()
    check_baseline(state, request)
    op, data = request["operation"], request["data"]
    if op == "profile" and type(data) is str:
        hw.switch(state, data)
    elif op == "fan":
        hw.set_fan_mode(state, data)
    elif op == "fan-probe" and data is None:
        hw.probe_fans(state)
    elif op in ("limits", "probe"):
        hw.apply(state, data, probe=op == "probe")
    elif op == "load" and data is None and state.can_connect():
        if state.can_load:
            load_module("lenovo_wmi_gamezone")
            for _ in range(30):
                if hw.device():
                    break
                time.sleep(0.1)
            else:
                raise PowerError(_text("Модуль загружен, но устройство GameZone не появилось.",
                                       "The module loaded, but no GameZone device appeared."))
        if state.can_load_other and hw.state().can_load_other:
            try:
                load_module("lenovo_wmi_other")
            except (OSError, subprocess.SubprocessError):
                if not state.can_load_extra:
                    raise
        if state.can_load_extra and hw.state().can_load_extra:
            load_module("legion_power_extra")
            if not hw.extra_enabled():
                raise PowerError(_text("Интерфейс расширения не обнаружен. Проверьте версию модуля.",
                                       "Extension interface not detected. Check the module version."))
        if state.can_load_other:
            for _ in range(30):
                if hw.native_attributes() or hw.extra_enabled():
                    break
                time.sleep(0.1)
            else:
                raise PowerError(_text("Драйвер Other Mode загружен, но интерфейс параметров не появился.",
                                       "The Other Mode driver loaded, but the settings interface did not appear."))
    else:
        raise PowerError(_text("Неизвестная или недоступная операция.", "Unknown or unavailable operation."))


def load_module(name: str) -> None:
    subprocess.run(["/usr/sbin/modprobe", name], check=True,
                   env={"PATH": "/usr/sbin:/usr/bin"}, timeout=20)


def helper() -> int:
    if os.geteuid() != 0:
        print(_text("Для записи необходима авторизация администратора.",
                    "Administrator authorization is required to make changes."), file=sys.stderr)
        return 1
    try:
        if sys.argv[1:] not in (["--request"], ["--request-en"]):
            raise PowerError(_text("Неверные аргументы.", "Invalid arguments."))
        # Until the ready signal, neither sudo nor pkexec has received an
        # operation. A failed authentication therefore cannot cause a retry
        # of a partially completed write. No passwords travel on this pipe.
        sys.stdout.buffer.write(READY)
        sys.stdout.buffer.flush()
        line = sys.stdin.buffer.readline(MAX_REQUEST + 1)
        if len(line) > MAX_REQUEST or not line.endswith(b"\n"):
            raise PowerError(_text("Неполный или слишком длинный запрос.", "Incomplete or oversized request."))
        request = json.loads(line.decode("ascii"))
        if request == {"operation": "auth-check"}:
            return 0
        fd = os.open("/run/legion-power.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            execute(Hardware(), request)
        finally:
            os.close(fd)
    except BlockingIOError:
        print(_text("Уже выполняется другая операция.", "Another operation is in progress."), file=sys.stderr)
        return 1
    except (PowerError, OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(helper())
