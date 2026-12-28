"""Read-only, unprivileged sampling. No WMI setters, helper, files or daemons."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
from pathlib import Path
import re
import subprocess
import time

from . import i18n
from .i18n import tr
from .core import MODES, integer, optional


@dataclass
class Chip:
    temp_c: float | None = None
    power_w: float | None = None
    usage_pct: float | None = None
    clock_mhz: float | None = None
    fan_rpm: int | None = None
    clock_peak_mhz: float | None = None
    memory_mhz: float | None = None
    used_mib: float | None = None
    total_mib: float | None = None
    power_limit_w: float | None = None
    temp_source: str = ""
    power_source: str = ""
    clock_source: str = ""
    fan_source: str = ""


@dataclass
class Battery:
    status: str
    percent: int | None
    power_w: float | None
    health_pct: float | None
    cycles: int | None


@dataclass
class Sensor:
    name: str
    value: float
    unit: str
    source: str
    high: bool = False
    limit_c: float | None = None

    def display_name(self):
        # Keep history in the original units. A paused sample can be shown
        # in either language without reading the device again.
        name = self.name
        for word in ("Самое горячее ядро", "Вентилятор ", "ОЗУ", "датчик"):
            name = name.replace(word, tr(word))
        return name


@dataclass
class Sample:
    cpu: Chip = field(default_factory=Chip)
    gpu: Chip = field(default_factory=Chip)
    used_mib: float | None = None
    total_mib: float | None = None
    battery: Battery | None = None
    sensors: list[Sensor] = field(default_factory=list)
    profile: str = ""
    ac: bool | None = None
    gpu_status: str = ""
    gpu_name: str = ""
    note: str = ""
    simulated: bool = False

    def split_sensors(self):
        """Group CPU chiplets for presentation, preserving the raw JSON channels."""
        ccds, other = {}, []
        for sensor in self.sensors:
            if sensor.unit == "°C" and sensor.name in ("CPU · CCD1", "CPU · CCD2"):
                name = sensor.name.split()[-1]
                if name not in ccds or sensor.value > ccds[name].value:
                    ccds[name] = sensor
            else:
                other.append(sensor)
        return ccds, other


POWER_STATES = {"Charging": "Заряжается", "Discharging": "Разряжается", "Full": "Заряжена",
                "Not charging": "Зарядка остановлена"}


def elapsed_time():
    # Include suspended time so the plot does not bridge sleep and a long
    # suspend/resume interval cannot be mistaken for a one-second RAPL delta.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def bounded(value, low, high):
    return value if value is not None and low <= value <= high else None


def scaled(path, divisor, low, high):
    n = integer(path)
    return bounded(n / divisor, low, high) if n is not None and abs(n) <= 2**63 else None


def temperature(path: Path):
    # Reject absent channels, common sentinels, disabled or faulted sensors.
    prefix = path.name.split("_", 1)[0]
    if integer(path.with_name(prefix + "_fault")) == 1 or integer(path.with_name(prefix + "_enable")) == 0:
        return None
    return scaled(path, 1000, -30, 150)


def cpu_counters(path: Path):
    try:
        with path.open(encoding="ascii") as stream:
            fields = stream.readline().split()
        if len(fields) < 5 or fields[0] != "cpu":
            return None
        # The guest columns are already accounted for in user/nice.
        ticks = [int(n) for n in fields[1:9]]
        if any(not 0 <= t < 2**64 for t in ticks):
            return None
        return sum(ticks), sum(ticks[3:5])
    except (OSError, ValueError):
        return None


def package_energy(root: Path):
    # The enabled bit controls power capping. Some AMD systems have a working
    # energy counter with capping disabled. Never add nested "core" energy.
    for zone in (root / "class/powercap").glob("intel-rapl:*"):
        if (re.fullmatch(r"intel-rapl:\d+", zone.name)
                and optional(zone / "name") == "package-0"):
            n = bounded(integer(zone / "energy_uj"), 0, 2**63 - 1)
            maximum = bounded(integer(zone / "max_energy_range_uj"), 1, 2**63 - 1)
            if n is not None and (maximum is None or n <= maximum):
                return zone.name, n, maximum
    return None


class Counters:
    """Track only CPU deltas. Invalid or interrupted intervals are discarded."""
    def __init__(self):
        self.previous = None

    def update(self, now, ticks, energy, cpu: Chip):
        old = self.previous
        self.previous = (now, ticks, energy)
        if not old:
            return
        before, old_ticks, old_energy = old
        dt = now - before
        if not 0.1 <= dt <= 10:
            return
        if ticks and old_ticks:
            total = ticks[0] - old_ticks[0]
            idle = ticks[1] - old_ticks[1]
            if total > 0 and 0 <= idle <= total:
                cpu.usage_pct = round(100 * (total - idle) / total, 1)
        if energy and old_energy and energy[0] == old_energy[0] and energy[2] == old_energy[2]:
            delta = energy[1] - old_energy[1]
            maximum = energy[2]
            if delta < 0 and maximum and old_energy[1] > maximum * .9 and energy[1] < maximum * .1:
                delta += maximum
            watts = delta / dt / 1e6
            if 0 < watts <= 500:
                cpu.power_w = round(watts, 2)
                cpu.power_source = "RAPL · package-0"


def cpu_clocks(root: Path, cpu: Chip):
    policies = list((root / "devices/system/cpu/cpufreq").glob("policy[0-9]*"))
    for source in ("cpuinfo_avg_freq", "cpuinfo_cur_freq", "scaling_cur_freq"):
        values = [n for p in policies if (n := bounded(integer(p / source), 1, 10_000_000))]
        if values:
            cpu.clock_mhz = round(sum(values) / len(values) / 1000)
            cpu.clock_peak_mhz = round(max(values) / 1000)
            cpu.clock_source = source
            break


def system_memory(proc: Path, sample: Sample):
    fields = {k: int(v) for k, v in re.findall(r"^(MemTotal|MemAvailable):\s+(\d{1,15})\s+kB$",
                                                optional(proc / "meminfo"), re.MULTILINE)}
    total, avail = fields.get("MemTotal", 0), fields.get("MemAvailable", -1)
    if 0 <= avail <= total and total > 0:
        sample.used_mib = round((total - avail) / 1024, 1)
        sample.total_mib = round(total / 1024, 1)


def power_supply(root: Path, sample: Sample):
    mains = []
    for path in sorted((root / "class/power_supply").glob("*")):
        kind = optional(path / "type")
        if kind == "Mains":
            mains.append(integer(path / "online"))
        elif (kind == "Battery" and not sample.battery and integer(path / "present") != 0
              and optional(path / "scope") != "Device"):
            power = scaled(path / "power_now", 1e6, -500, 500)
            if power is None:
                volts = scaled(path / "voltage_now", 1e6, 0, 60)
                amps = scaled(path / "current_now", 1e6, -50, 50)
                if volts is not None and amps is not None:
                    power = bounded(volts * amps, -500, 500)
            health = None
            for units in ("energy", "charge"):
                full = bounded(integer(path / (units + "_full")), 1, 10**12)
                design = bounded(integer(path / (units + "_full_design")), 1, 10**12)
                if full and design:
                    health = bounded(round(100 * full / design, 1), 0, 125)
                    break
            status = optional(path / "status")
            sample.battery = Battery(status if status in POWER_STATES else "Unknown",
                                     bounded(integer(path / "capacity"), 0, 100),
                                     round(abs(power), 2) if power is not None else None, health,
                                     bounded(integer(path / "cycle_count"), 0, 100000))
    sample.ac = True if 1 in mains else False if 0 in mains else None


# Keep the draw separate from the enforced cap. Fan speed in nvidia-smi
# is a percentage and must never be shown in place of a tachometer.
NVIDIA_FIELDS = ("temperature.gpu,utilization.gpu,clocks.current.graphics,clocks.current.memory,"
                 "memory.used,memory.total,power.draw,enforced.power.limit")


def nvidia_sample(root: Path, sample: Sample) -> bool:
    devices = list((root / "bus/pci/drivers/nvidia").glob("????:??:??.?"))
    if not devices:
        return False
    sample.gpu_name = "NVIDIA"
    if len(devices) != 1:
        sample.gpu_status = tr("Обнаружено несколько GPU NVIDIA")
        return True
    runtime = optional(devices[0] / "power/runtime_status")
    if runtime != "active":
        sample.gpu_status = tr("Видеокарта спит") if runtime == "suspended" else tr("GPU недоступен")
        return True
    if os.geteuid() == 0:
        sample.gpu_status = tr("Откройте от обычного пользователя")
        return True
    try:
        run = subprocess.run(["/usr/bin/nvidia-smi", "--query-gpu=" + NVIDIA_FIELDS,
                              "--format=csv,noheader,nounits"], stdin=subprocess.DEVNULL,
                             capture_output=True, check=True, timeout=1.5,
                             env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"})
        fields = run.stdout.strip().decode("ascii")
        if "\n" in fields or len(fields.split(",")) != 8:
            raise ValueError
    except (OSError, ValueError, subprocess.SubprocessError):
        sample.gpu_status = tr("Нет ответа от nvidia-smi")
        return True
    gpu = sample.gpu
    for field_name, raw, maximum in zip(
            ("temp_c", "usage_pct", "clock_mhz", "memory_mhz", "used_mib", "total_mib", "power_w", "power_limit_w"),
            fields.split(","), (150, 100, 10000, 50000, 1_048_576, 1_048_576, 800, 800)):
        try:
            n = float(raw)
        except ValueError:
            continue
        if 0 <= n <= maximum and (n > 0 or field_name not in ("total_mib", "power_limit_w")):
            setattr(gpu, field_name, n)
    if gpu.used_mib is not None and gpu.total_mib is not None and gpu.used_mib > gpu.total_mib:
        gpu.used_mib = None
    if gpu.temp_c is not None:
        gpu.temp_source = "NVIDIA · temperature.gpu"
    if gpu.power_w is not None:
        gpu.power_source = "NVIDIA · power.draw"
    if gpu.clock_mhz is not None:
        gpu.clock_source = "NVIDIA · clocks.current.graphics"
    return True


def _chip_power(path: Path, chip: Chip, source: str):
    for key in ("power1_average", "power1_input"):
        value = scaled(path / key, 1e6, 0, 800)
        if value is not None:
            chip.power_w, chip.power_source = round(value, 2), f"{source} · {key}"
            break


def _cpu_sensors(path: Path, name: str, sample: Sample):
    choices = []
    cores = []
    for field in sorted(path.glob("temp*_input")):
        n = temperature(field)
        if n is None:
            continue
        label = optional(path / field.name.replace("_input", "_label"))
        if label.startswith("Core "):
            cores.append(n)
        elif ccd := re.fullmatch(r"T?(CCD\d+)", label, flags=re.IGNORECASE):
            sample.sensors.append(Sensor("CPU · " + ccd[1].upper(), n, "°C", name + " · " + label))
        else:
            rank = {"Tdie": 0, "Package id 0": 0, "Tctl": 1}.get(label, 2)
            choices.append((rank, -n, label))
    if choices:
        _, value, label = min(choices)
        sample.cpu.temp_c = -value
        sample.cpu.temp_source = " · ".join(filter(None, (name, label)))
    if cores:
        sample.sensors.append(Sensor("Самое горячее ядро", max(cores), "°C", name))
        if sample.cpu.temp_c is None:
            sample.cpu.temp_c, sample.cpu.temp_source = max(cores), name + " · max"
    if sample.cpu.power_w is None:
        _chip_power(path, sample.cpu, name)


def _drm_gpu(path: Path, name: str, sample: Sample):
    chip = sample.gpu
    sample.gpu_name = {"amdgpu": "AMD Radeon", "i915": "Intel", "xe": "Intel"}[name]
    value = temperature(path / "temp1_input")
    if value is not None:
        chip.temp_c, chip.temp_source = value, name + " · temp1"
    _chip_power(path, chip, name)
    chip.clock_mhz = scaled(path / "freq1_input", 1e6, 0, 10000)
    if chip.clock_mhz is not None:
        chip.clock_source = name + " · freq1"
    chip.memory_mhz = scaled(path / "freq2_input", 1e6, 0, 50000)
    chip.usage_pct = bounded(integer(path / "device/gpu_busy_percent"), 0, 100)
    chip.used_mib = scaled(path / "device/mem_info_vram_used", 2**20, 0, 1048576)
    chip.total_mib = scaled(path / "device/mem_info_vram_total", 2**20, 1, 1048576)
    if name in ("xe", "i915") and chip.clock_mhz is None:
        for card in (path / "device/drm").glob("card[0-9]*"):
            for field in ("gt_cur_freq_mhz", "tile0/gt0/freq0/cur_freq"):
                n = bounded(integer(card / field), 0, 10000)
                if n is not None:
                    chip.clock_mhz, chip.clock_source = n, name + " · " + field
                    return


def _fans(path: Path, name: str, sample: Sample, lpcn: bool, lenovo_channels: set[str]):
    for field in sorted(path.glob("fan[0-9]*_input")):
        index = field.name[3:-6]
        prefix = "fan" + index
        if name == "legion_power" and index in lenovo_channels:
            continue
        rpm = bounded(integer(field), 0, 30000)
        if (rpm is None or integer(path / (prefix + "_fault")) == 1
                or integer(path / (prefix + "_enable")) == 0):
            continue
        if name == "lenovo_wmi_other":
            lenovo_channels.add(index)
        label = optional(path / (prefix + "_label")).lower()
        # The fixed mapping is only known for this board. On other machines
        # prefer reported labels, or keep channels numbered.
        role = None
        if re.search(r"\bgpu\b", label) or name in ("amdgpu", "nouveau", "nvidia"):
            role = sample.gpu
        elif re.search(r"\bcpu\b", label):
            role = sample.cpu
        elif lpcn and name in ("lenovo_wmi_other", "legion_power") and not label:
            role = {"1": sample.cpu, "2": sample.gpu}.get(index)
        if role and role.fan_rpm is None:
            role.fan_rpm, role.fan_source = rpm, name + " · " + prefix
        else:
            sample.sensors.append(Sensor("Вентилятор " + index, rpm, "об/мин", name))


def _extra_temperatures(path: Path, name: str, sample: Sample, counts: dict):
    if name == "nvme":
        kind = "SSD"
    elif name in ("spd5118", "jc42"):
        kind = "ОЗУ"
    elif name.startswith(("mt79", "iwlwifi", "ath11k", "ath12k")):
        kind = "Wi-Fi"
    else:
        return
    counts[kind] = counts.get(kind, 0) + 1
    title = f"{kind} {counts[kind]}" if kind != "Wi-Fi" or counts[kind] > 1 else kind
    for field in sorted(path.glob("temp*_input")):
        prefix = field.name.split("_")[0]
        if prefix != "temp1" and kind != "SSD":
            continue
        n = temperature(field)
        if n is None:
            continue
        label = optional(path / (prefix + "_label"))
        suffix = "" if prefix == "temp1" else " · " + (label or prefix).replace("Sensor", "датчик")
        alarm = next((level for level in ("crit", "max")
                      if integer(path / f"{prefix}_{level}_alarm") == 1), "")
        limit = scaled(path / f"{prefix}_{alarm}", 1000, -30, 150) if alarm else None
        sample.sensors.append(Sensor(title + suffix, n, "°C", " · ".join(filter(None, (name, label))),
                                     bool(alarm), limit))


def hwmon(root: Path, sample: Sample, nvidia: bool):
    base = root / "class/hwmon"
    dmi = root / "class/dmi/id"
    lpcn = optional(dmi / "product_name") == "82WM" and optional(dmi / "bios_version") == "LPCN62WW"
    counts = {}
    chips = []
    for path in sorted(base.glob("hwmon*"), key=lambda p: (len(p.name), p.name)):
        name = optional(path / "name")
        if not name or optional(path / "device/power/runtime_status") in ("suspended", "suspending", "resuming"):
            continue
        chips.append((name, path))
    gpu_paths = [(name, path) for name, path in chips if name in ("amdgpu", "i915", "xe")]
    if not nvidia and len(gpu_paths) == 1:
        name, path = gpu_paths[0]
        _drm_gpu(path, name, sample)
    # Prefer the kernel tachometer per channel. A missing or unreadable
    # second tachometer must not hide a valid companion reading.
    lenovo_channels = set()
    for name, path in sorted(chips, key=lambda chip: chip[0] == "legion_power"):
        if name in ("coretemp", "k10temp", "zenpower"):
            _cpu_sensors(path, name, sample)
        if name in ("amdgpu", "i915", "xe") and (nvidia or len(gpu_paths) != 1):
            continue
        if name == "nvidia" and sample.gpu_status:
            continue
        _fans(path, name, sample, lpcn, lenovo_channels)
        _extra_temperatures(path, name, sample, counts)
    if sample.cpu.temp_c is None:
        for zone in (root / "class/thermal").glob("thermal_zone*"):
            if optional(zone / "type") in ("x86_pkg_temp", "cpu-thermal"):
                n = scaled(zone / "temp", 1000, -30, 150)
                if n is not None:
                    sample.cpu.temp_c, sample.cpu.temp_source = n, "thermal · " + optional(zone / "type")
                    break
    if (lpcn and sample.cpu.fan_rpm is None and sample.gpu.fan_rpm is None
            and not any(s.unit == "об/мин" for s in sample.sensors)
            and os.uname().release.startswith("7.0.")):
        version = optional(root / "module/legion_power_extra/version")
        if version in ("0.1.0", "0.2.0"):
            sample.note = tr("Для оборотов вентиляторов обновите модуль legion-power-extra-dkms до версии 0.5.0.")
        elif not version:
            sample.note = tr("Для оборотов вентиляторов нужен подключённый модуль legion-power-extra-dkms 0.5.0.")


class Sampler:
    """One sampler per viewer. A caller never needs permission to write."""
    def __init__(self, root=Path("/sys")):
        self.root = root
        self.proc = Path("/proc") if root == Path("/sys") else root / "proc"
        self.counters = Counters()

    def _deltas(self, cpu):
        ticks = cpu_counters(self.proc / "stat")
        energy = package_energy(self.root)
        self.counters.update(elapsed_time(), ticks, energy, cpu)

    def prime(self):
        self._deltas(Chip())

    def read(self):
        sample = Sample()
        self._deltas(sample.cpu)
        cpu_clocks(self.root, sample.cpu)
        system_memory(self.proc, sample)
        power_supply(self.root, sample)
        for profile in (self.root / "class/platform-profile").glob("platform-profile-*"):
            if optional(profile / "name") == "lenovo-wmi-gamezone":
                mode = optional(profile / "profile")
                sample.profile = mode if mode in MODES else ""
                break
        nvidia = nvidia_sample(self.root, sample)
        hwmon(self.root, sample, nvidia)
        return sample


def example(second: float, profile: str, *, chiplets=True) -> Sample:
    """Synthetic history exclusively for the built-in, visibly marked demo."""
    a, b = math.sin(second / 5), math.sin(second / 3)
    sample = Sample(profile=profile, ac=True, simulated=True, gpu_name="NVIDIA GeForce RTX")
    sample.cpu = Chip(temp_c=66 + 5*a + 3*b, power_w=39 + 11*b, usage_pct=32 + 20*b,
                      clock_mhz=3260 + 300*b, clock_peak_mhz=4790, fan_rpm=3000 + 100*round(3*a))
    sample.gpu = Chip(temp_c=57 + 4*b, power_w=78 + 20*a, usage_pct=77 + 18*a,
                      clock_mhz=2295 + 105*a, memory_mhz=8001, fan_rpm=2700 + 100*round(2*b),
                      used_mib=4800, total_mib=8192, power_limit_w=110)
    sample.used_mib, sample.total_mib = 13600, 31760
    sample.battery = Battery("Not charging", 78, 0, 98, 26)
    ccds = (("CPU · CCD1", 65), ("CPU · CCD2", 64)) if chiplets else ()
    sample.sensors = [Sensor(name, number, "°C", "Демо") for name, number in
                      (*ccds, ("SSD 1", 41), ("SSD 2", 49), ("ОЗУ 1", 52), ("ОЗУ 2", 50), ("Wi-Fi", 42))]
    return sample


def format_value(n, unit="", digits=0):
    if n is None:
        return ""
    text = f"{n:.{digits}f}"
    if i18n.language == "ru":
        text = text.replace(".", ",")
    return text + (" " + tr(unit) if unit else "")


def memory(used, total):
    if used is None or total is None:
        return ""
    return f"{format_value(used / 1024, digits=1)} / {format_value(total / 1024, tr('ГиБ'), 1)}"


def battery_values(battery: Battery | None):
    """Unreported values stay blank, including an unknown charge state."""
    if battery is None:
        return ("",) * 5
    return (format_value(battery.percent, "%"), tr(POWER_STATES.get(battery.status, "")),
            format_value(battery.power_w, tr("Вт"), 1), format_value(battery.health_pct, "%", 1),
            format_value(battery.cycles))


def describe(sample: Sample) -> str:
    lines = [tr("Мониторинг  ·  ") + time.strftime("%H:%M:%S") + "  ·  " + tr(MODES.get(sample.profile, "Linux"))]
    ccds, others = sample.split_sensors()
    for name, chip in (("CPU", sample.cpu), ("GPU", sample.gpu)):
        fields = [format_value(chip.temp_c, "°C", 1), format_value(chip.power_w, tr("Вт"), 1),
                  format_value(chip.usage_pct, "%"), format_value(chip.clock_mhz, tr("МГц"))]
        if name == "CPU":
            fields[1:1] = [key + " " + format_value(sensor.value, "°C", 1)
                           for key, sensor in sorted(ccds.items())]
        if chip.clock_peak_mhz is not None:
            fields.append(tr("максимум ") + format_value(chip.clock_peak_mhz, tr("МГц")))
        if chip.memory_mhz is not None:
            fields.append(tr("память ") + format_value(chip.memory_mhz, tr("МГц")))
        if chip.fan_rpm is not None:
            fields.append(tr("вентилятор ") + format_value(chip.fan_rpm, tr("об/мин")))
        if any(fields):
            lines.append(name + "   " + "  ·  ".join(filter(None, fields)))
    if sample.gpu.power_limit_w is not None:
        lines.append(tr("Лимит GPU  ") + format_value(sample.gpu.power_limit_w, tr("Вт"), 1))
    if vram := memory(sample.gpu.used_mib, sample.gpu.total_mib):
        lines.append(tr("Видеопамять  ") + vram)
    if ram := memory(sample.used_mib, sample.total_mib):
        lines.append(tr("ОЗУ  ") + ram)
    charge, state, power, health, cycles = battery_values(sample.battery)
    fields = [charge, state, power, health and tr("остаточная ёмкость ") + health, cycles and tr("циклы ") + cycles]
    if any(fields):
        lines.append(tr("Батарея  ") + "  ·  ".join(filter(None, fields)))
    for sensor in others:
        note = (tr("  ·  сигнал датчика") + (tr(" при {0:g} °C").format(sensor.limit_c) if sensor.limit_c is not None else "")
                if sensor.high else "")
        lines.append(sensor.display_name() + "  " + format_value(sensor.value, sensor.unit, int(sensor.unit == "°C")) + note)
    return "\n".join(lines)


def run_cli(as_json=False, watch=False):
    from dataclasses import asdict
    import json
    sampler = Sampler()
    try:
        sampler.prime()
        time.sleep(0.35)
        while True:
            start = time.monotonic()
            sample = sampler.read()
            if as_json:
                data = asdict(sample)
                for sensor, item in zip(sample.sensors, data["sensors"]):
                    item.update(name=sensor.display_name(), unit=tr(sensor.unit), source=tr(sensor.source))
                print(json.dumps({"timestamp": time.time(), **data}, ensure_ascii=False), flush=True)
            else:
                print(describe(sample), flush=True)
            if not watch:
                return 0
            time.sleep(max(.1, 1 - (time.monotonic() - start)))
    except KeyboardInterrupt:
        return 0
