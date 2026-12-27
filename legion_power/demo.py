"""In-memory examples and offline replay of a local capabilities report.

Neither the examples nor imported data are a source of hardware settings.
No Hardware object, sysfs tree, subprocess, or user profile is used here.
"""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import re

from . import client, core
from .i18n import tr
from .core import Limit, MODES, PowerError, State

# These are test inputs, not a model database. Some combinations deliberately
# exercise missing fields. Their ranges must never be fallback values on a PC.
# Tuple order: value, minimum, maximum, increment, default.
_CONTROLS = {
    "spl": (65, 30, 115, 1, 70), "sppt": (85, 45, 130, 1, 85),
    "fppt": (100, 60, 150, 1, 102), "ipl": (160, 80, 200, 1, 160),
    "apu_spl": (45, 15, 65, 1, 45), "tau": (56, 1, 128, 1, 56),
    "cross": (45, 25, 105, 1, 55),
    "spl_cl": (40, 20, 85, 1, 50), "sppt_cl": (55, 30, 105, 1, 60),
    "fppt_cl": (75, 35, 115, 1, 80), "ipl_cl": (100, 50, 150, 1, 100),
    "ctgp": (80, 55, 120, 5, 80), "boost": (0, 0, 25, 5, 0),
    "gpu_to_cpu": (0, 0, 15, 5, 0), "offset": (55, 15, 80, 1, 55),
    "bpl": (80, 50, 120, 5, 80),
    "cpu_temp": (95, 85, 100, 1, 100), "gpu_temp": (82, 75, 87, 1, 87),
}

SAMPLES = {
    "amd-8": ("82WM", "Legion R9000P ARX8", "LPCN62WW",
              "spl sppt fppt cross ctgp boost gpu_to_cpu offset cpu_temp gpu_temp"),
    "intel-8": ("82WK", "Legion Pro 5 16IRX8", "KWCN54WW",
                "spl sppt tau cross ctgp boost offset cpu_temp gpu_temp"),
    "amd-9": ("83DH", "Legion Slim 5 16AHP9", "NRCN20WW", "spl sppt fppt apu_spl cpu_temp"),
    "intel-9": ("83DF", "Legion Pro 5 16IRX9", "N0CN32WW", "spl sppt"),
    "amd-10": ("83RU", "Legion Pro 7 16AFR10H", "SMCN19WW",
               "spl sppt fppt ipl spl_cl sppt_cl fppt_cl ipl_cl ctgp boost gpu_to_cpu bpl cpu_temp gpu_temp"),
    "intel-10": ("83EY", "Legion 9 18IAX10", "RZCN50WW",
                 "spl sppt tau cross ctgp boost offset cpu_temp gpu_temp"),
}

# Synthetic, per-mode, read-only observations, independent of the Custom slots.
_PRESETS = {
    "low-power": {"spl": 55, "sppt": 65, "fppt": 75, "cross": 35, "ctgp": 55, "boost": 10,
                  "offset": 20, "gpu_to_cpu": 15},
    "balanced": {"spl": 70, "sppt": 85, "fppt": 102, "cross": 55, "ctgp": 80, "boost": 0,
                 "offset": 55, "gpu_to_cpu": 0},
    "performance": {"spl": 95, "sppt": 125, "fppt": 145, "cross": 70, "ctgp": 115, "boost": 25,
                    "offset": 70, "gpu_to_cpu": 0},
}

def _limit(key, fields, extra=False, writable=True):
    source = "legion_power_extra" if extra else "attributes"
    # Symbolic paths for the same display and validation code as the real UI.
    path = Path("demo") / source / core.ATTRS[key]
    return Limit(path, *fields, writable=writable, raw_step=fields[3])


def sample(name: str) -> State:
    model, product, bios, keys = SAMPLES[name]
    data = _CONTROLS.copy()
    if name == "amd-8":
        data.update(spl=(70, 50, 115, 1, 70), sppt=(85, 60, 130, 1, 85),
                    fppt=(102, 70, 150, 1, 102), cross=(55, 30, 105, 1, 55))
    if name == "intel-10":
        data.update(spl=(100, 45, 180, 1, 110), sppt=(150, 60, 225, 1, 175),
                    cross=(65, 25, 125, 1, 65), ctgp=(125, 60, 150, 5, 125),
                    boost=(15, 0, 25, 5, 25), offset=(40, 0, 160, 1, 40))
    extra = name == "amd-8"
    limits = {k: _limit(k, data[k], extra and k in core.EXTRA_KEYS) for k in keys.split()}
    return State(model, product, bios, True, "custom", tuple(MODES), Path("demo-profile"), limits,
                 extra=extra, vendor="Intel" if name.startswith("intel") else "AMD", simulated=True)


def from_report(path: Path) -> State:
    """Rebuild a display state from data only. Never accept paths or operations."""
    invalid = PowerError(tr("Нужен корректный отчёт legion-power report в формате JSON."))
    if not path.is_file():
        raise invalid
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise invalid
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise invalid from exc
    if type(data) is not dict or data.get("format") != "legion-power-capabilities-v1":
        raise invalid
    model, bios, vendor = (data.get(key) for key in ("model", "bios", "vendor"))
    gen, ac, mode = (data.get(key) for key in ("generation", "ac", "mode"))
    choices, controls = data.get("choices"), data.get("limits")
    if (model is not None and (type(model) is not str or not re.fullmatch(r"[A-Z0-9]{4}", model))
            or bios is not None and (type(bios) is not str or not re.fullmatch(r"[A-Z0-9]{4}[0-9]{2}WW", bios))
            or vendor not in ("AMD", "Intel", None)
            or gen is not None and (type(gen) is not int or gen not in (8, 9, 10))
            or ac is not None and type(ac) is not bool
            or mode is not None and (type(mode) is not str or mode not in MODES)
            or type(choices) is not list or any(type(k) is not str or k not in MODES for k in choices)
            or len(set(choices)) != len(choices)
            or any(type(data.get(k)) is not bool for k in ("extra", "profile_present", "profile_writable"))
            or type(controls) is not dict or not controls.keys() <= core.ATTRS.keys()):
        raise invalid
    limits = {}
    for key in core.ATTRS:
        if key not in controls:
            continue
        item = controls[key]
        fields = ("value", "min", "max", "step", "default", "raw_step")
        if (type(item) is not dict or item.get("attribute") != core.ATTRS[key]
                or item.get("unit") != core.json_unit(key) or type(item.get("preset", False)) is not bool
                or item.get("source") not in ("extra", "native") or type(item.get("writable")) is not bool
                or any(k not in item or item[k] is not None and
                       (type(item[k]) is not int or abs(item[k]) > 2**32) for k in fields)):
            raise invalid
        values = tuple(item[k] for k in fields[:5])
        limit = _limit(key, values, item["source"] == "extra", item["writable"])
        if mode in core.STANDARD:
            if model == "82WM" and bios == "LPCN62WW" and not item.get("preset"):
                continue
            limits[key] = Limit(limit.path, limit.value, None, None, None, None, False,
                                preset=item.get("preset", False))
        else:
            limits[key] = replace(limit, raw_step=item["raw_step"], preset=item.get("preset", False))
    device = Path("demo-profile") if data["profile_present"] else None
    product = f"Legion Gen {gen}" if gen else "Lenovo"
    return State(model or "", product, bios or "", ac, mode or "", tuple(choices), device, limits,
                 extra=data["extra"], vendor=vendor or "", profile_writable=data["profile_writable"],
                 simulated=True)


class Demo:
    def __init__(self, state: State, *, examples=False):
        if not state.simulated:
            raise PowerError(tr("Для деморежима требуется пример или отчёт."))
        self._state = state
        self.examples = examples
        self._profiles = {state.mode: state.limits}
        if examples and state.mode == "custom":
            for mode, preset in _PRESETS.items():
                self._profiles[mode] = {
                    k: Limit(v.path, preset.get(k, v.default), None, None, None, None, False,
                             preset=state.extra)
                    for k, v in state.limits.items() if k in preset or k in core.THERMAL}
            presets = {mode: {k: v.value for k, v in self._profiles[mode].items()
                              if state.limits[k].editable and state.limits[k].accepts(v.value)}
                       for mode in _PRESETS}
            self._state = replace(state, presets=presets, fan_full_speed=False if state.extra else None)
        self._custom = self._state

    def state(self) -> State:
        return self._state

    def send(self, payload: dict) -> None:
        state = self._state
        core.check_baseline(state, payload)
        operation = payload["operation"]
        if operation not in ("limits", "profile", "fan"):
            raise PowerError(tr("В деморежиме эта операция недоступна."))
        data = client.request(state, operation, payload["data"])["data"]
        if operation == "profile":
            self._state = (self._custom if data == "custom" and self._custom.mode == "custom" else
                           replace(state, mode=data, limits=self._profiles.get(data, {}),
                                   presets={}, fan_full_speed=None))
        elif operation == "fan":
            self._state = replace(state, fan_full_speed=data)
        else:
            limits = state.limits.copy()
            for key, value in data.items():
                limits[key] = replace(limits[key], value=value)
            self._profiles[state.mode] = limits
            self._state = replace(state, limits=limits)
        if self._state.mode == "custom":
            self._custom = self._state
