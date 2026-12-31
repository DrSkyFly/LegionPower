"""User-side communication and per-machine Custom snapshots."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from . import core, i18n
from .i18n import tr
from .core import ATTRS, MODES, NEED_AC, PowerError, State, plan_limits

LABELS = {
    "spl": ("Длительный", "SPL", "Лимит процессора при длительной нагрузке."),
    "sppt": ("Кратковременный", "sPPT", "Лимит процессора на коротких интервалах."),
    "fppt": ("Пиковый", "fPPT", "Лимит для самых коротких всплесков нагрузки."),
    "ipl": ("Мгновенный", "IPL", "Мгновенный предел мощности процессора."),
    "apu_spl": ("Мощность APU", "APU SPL", "Длительный предел мощности APU со встроенной графикой."),
    "tau": ("Окно усреднения", "PL1 Tau", "Время усреднения мощности для длительного лимита CPU."),
    "spl_cl": ("Длительный с GPU", "SPL CL", "Длительный лимит CPU при совместной нагрузке."),
    "sppt_cl": ("Короткий с GPU", "sPPT CL", "Кратковременный лимит CPU при совместной нагрузке."),
    "fppt_cl": ("Пиковый с GPU", "fPPT CL", "Пиковый лимит CPU при совместной нагрузке."),
    "ipl_cl": ("Мгновенный с GPU", "IPL CL", "Мгновенный предел CPU при совместной нагрузке."),
    "bpl": ("Базовая мощность", "BPL", "Базовый лимит мощности видеокарты NVIDIA."),
    "cross": ("Совместная нагрузка", "Cross Load", "Лимит CPU при одновременной нагрузке на видеокарту."),
    "ctgp": ("Мощность видеокарты", "cTGP", "Настраиваемый лимит видеокарты в прошивке."),
    "boost": ("Dynamic Boost", "CPU → GPU", "Сколько мощности можно передать видеокарте от процессора."),
    "gpu_to_cpu": ("Обратный Boost", "GPU → CPU", "Сколько мощности можно передать процессору от видеокарты."),
    "offset": ("Порог CPU для GPU", "TPP · AC Offset",
               "При работе от сети, когда процессор достигает этого порога мощности, "
               "система начинает регулировать мощность видеокарты. Ватты здесь относятся к процессору."),
    "cpu_temp": ("Порог процессора", "CPU", "При достижении этого порога прошивка может снизить мощность процессора."),
    "gpu_temp": ("Порог видеокарты", "GPU", "При достижении этого порога прошивка может снизить мощность видеокарты."),
}
UPGRADE_EXTRA = ("Для температурных порогов, штатных лимитов и оборотов вентиляторов обновите "
                 "legion-power-extra-dkms до версии 0.5.0.")


def label_for(key: str, vendor: str) -> tuple[str, str, str]:
    title, abbr, tip = LABELS[key]
    if key in core.INTEL_NAMES and vendor != "AMD":
        intel = core.INTEL_NAMES[key].upper().replace("_", " ")
        abbr = intel if vendor == "Intel" else f"{intel} / {abbr}"
    return tr(title), abbr, tr(tip)


DRIVER_LABELS = {"cpu_long": "CPU · длительный лимит RAPL",
                 "cpu_short": "CPU · кратковременный лимит RAPL",
                 "gpu": "GPU · действующий лимит NVIDIA"}


def driver_limits(hw: core.Hardware, state: State) -> dict[str, float]:
    """Best-effort, user-side readings only. Never used to plan a write."""
    if state.simulated or not state.device or state.mode not in core.STANDARD:
        return {}
    found = {}
    # Read a single package only. An energy counter is not a power limit.
    for zone in (hw.root / "class/powercap").glob("intel-rapl:*"):
        if (not re.fullmatch(r"intel-rapl:[0-9]+", zone.name)
                or core.optional(zone / "name") != "package-0"
                or core.integer(zone / "enabled") != 1):
            continue
        for field in zone.glob("constraint_*_name"):
            key = {"long_term": "cpu_long", "short_term": "cpu_short"}.get(core.optional(field))
            if key:
                micro = core.integer(field.with_name(field.name.removesuffix("name") + "power_limit_uw"))
                if micro is not None and 0 < micro <= 500_000_000:
                    found[key] = micro / 1_000_000
    devices = list((hw.root / "bus/pci/drivers/nvidia").glob("????:??:??.?"))
    if (len(devices) != 1 or core.optional(devices[0] / "power/runtime_status") != "active"
            or os.geteuid() == 0):
        return found
    try:
        info = subprocess.run(["/usr/bin/nvidia-smi", "--query-gpu=enforced.power.limit",
                               "--format=csv,noheader,nounits"], stdin=subprocess.DEVNULL,
                              capture_output=True, check=True, timeout=1.5,
                              env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"})
        watts = float(info.stdout.strip())
        if 0 < watts <= 500:
            found["gpu"] = watts
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return found


def status(state: State) -> dict:
    return {"model": state.model, "product": state.product, "bios": state.bios,
            "vendor": state.vendor, "generation": state.generation, "simulated": state.simulated,
            "mode": state.mode, "choices": state.choices, "ac": state.ac, "extra": state.extra,
            "profile_writable": state.profile_writable, "extra_version": state.extra_version or None,
            "fan_full_speed": state.fan_full_speed, "presets": state.presets,
            "can_load": state.can_load, "can_load_other": state.can_load_other, "can_load_extra": state.can_load_extra,
            "limits": {k: {"value": v.value, "min": v.low, "max": v.high,
                           "step": v.step, "raw_step": v.raw_step, "default": v.default,
                           "unit": core.json_unit(k), "attribute": ATTRS[k], "preset": v.preset,
                           "source": v.source, "writable": v.writable,
                           "editable": state.editing and v.editable,
                           "reason": (v.reason or None) if state.mode not in core.STANDARD else None}
                       for k, v in state.limits.items()}}


def report(state: State, release: str) -> dict:
    """Portable description. Include only known tokens and bounded data types."""
    data = status(state)
    kernel = re.match(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", release)
    return {"format": "legion-power-capabilities-v1", "kernel": kernel[0] if kernel else None,
            "model": state.model if re.fullmatch(r"[A-Z0-9]{4}", state.model) else None,
            "bios": state.bios if re.fullmatch(r"[A-Z0-9]{4}[0-9]{2}WW", state.bios) else None,
            "vendor": state.vendor if state.vendor in ("AMD", "Intel") else None,
            "generation": state.generation, "ac": state.ac, "simulated": state.simulated,
            "profile_present": bool(state.device), "profile_writable": state.profile_writable,
            "mode": state.mode if state.mode in MODES else None,
            "choices": [k for k in state.choices if k in MODES],
            "can_load": state.can_load, "can_load_other": state.can_load_other,
            "can_load_extra": state.can_load_extra, "extra": state.extra,
            "extra_version": state.extra_version or None, "limits": data["limits"]}


def _stage_grids(state: State, stages: tuple[str, ...]) -> dict[str, range]:
    """Keep the steps that fit between the other stages, including fixed ones."""
    grids = {}
    minimum = 0
    for k in stages:
        item = state.limits[k]
        grid = (range(item.low, item.high + 1, item.step) if item.editable
                else range(item.value, item.value + 1))
        grid = grid[bisect_left(grid, minimum):]
        if not grid:
            raise PowerError(tr("Диапазоны лимитов CPU несовместимы."))
        grids[k] = grid
        minimum = grid[0]
    maximum = grids[stages[-1]][-1]
    for k in reversed(stages[:-1]):
        grid = grids[k]
        grids[k] = grid[:bisect_right(grid, maximum)]
        maximum = grids[k][-1]
    return grids


def edit_limit(state: State, changes: dict[str, int], key: str, value: int) -> dict[str, int]:
    """Preview one manual edit. Explicit requests and presets stay strict."""
    limit = state.limits[key]
    if not limit.editable or not limit.accepts(value):
        return changes.copy()
    draft = changes | {key: value}
    for stages in state.cpu_ladders():
        if key not in stages or len(stages) < 2:
            continue
        grids = _stage_grids(state, stages)

        # Keep the user's choice wherever possible, then move only the
        # neighbours it crosses, rounding outwards on each firmware grid.
        pivot = stages.index(key)
        for k, grid in grids.items():
            current = draft.get(k, state.limits[k].value)
            draft[k] = max(grid[0], min(current, grid[-1]))
        ceiling = floor = draft[key]
        for k in reversed(stages[:pivot]):
            grid = grids[k]
            draft[k] = ceiling = min(draft[k], grid[bisect_right(grid, ceiling) - 1])
        for k in stages[pivot + 1:]:
            grid = grids[k]
            draft[k] = floor = max(draft[k], grid[bisect_left(grid, floor)])
    return {k: n for k, n in draft.items() if n != state.limits[k].value}


def copy_profile(state: State, mode: str, changes: dict[str, int]) -> dict[str, int]:
    """Prepare a preview. Leave edits alone where a profile has no usable value."""
    if mode not in core.STANDARD or mode not in state.choices or not state.presets.get(mode):
        raise PowerError(tr("Для этого профиля нет доступных значений BIOS."))
    return plan_limits(state, changes | state.presets[mode])


def request(state: State, op: str, data=None) -> dict:
    if op in ("limits", "probe"):
        data = plan_limits(state, data)
        if not data:
            raise PowerError(tr("Значения уже установлены."))
    elif op == "fan":
        core.check_fan_request(state, data)
    elif op == "fan-probe" and data is None:
        core.check_fan_request(state, True)
    elif op == "profile":
        if (not state.device or not state.profile_writable or not state.mode
                or data not in state.choices or data not in MODES):
            raise PowerError(tr("Профиль недоступен."))
        if data in NEED_AC and state.ac is not True:
            raise PowerError(tr("Подключите блок питания."))
    elif op != "load" or not state.can_connect():
        raise PowerError(tr("Операция недоступна."))
    return {"operation": op, "model": state.model, "mode": state.mode,
            "before": state.values(), "layout": state.layout(), "data": data}


HELPER = Path("/usr/lib/legion-power/legion_power/core.py")


def system_helper() -> str:
    # Never use unattended sudo on a Python file from a user-writable source
    # tree. The installed helper runs in Python isolated mode (-I).
    try:
        for path in (HELPER, *HELPER.parents):
            st = path.lstat()
            if st.st_uid or st.st_mode & 0o022 or path.is_symlink():
                raise PowerError(tr("Проверьте владельца и права системного обработчика Legion Power."))
        if (not HELPER.is_file() or not os.access(HELPER, os.X_OK)
                or core.READY.strip() not in HELPER.read_bytes()):
            raise PowerError(tr("Для записи обновите системный пакет Legion Power и перезапустите приложение."))
    except OSError as exc:
        raise PowerError(tr("Установите системный пакет Legion Power для управления ноутбуком.")) from exc
    return str(HELPER)


def _exchange(argv: list[str], data: bytes, *, optional=False) -> bool:
    """Return False only when sudo could not start a helper, before dispatch."""
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, bufsize=0)
    except (FileNotFoundError, PermissionError):
        if optional:
            return False
        raise PowerError(tr("Не удалось запустить авторизацию. Проверьте установку pkexec."))
    with proc:
        messages = bytearray()
        # A sudo warning can precede the helper's banner. Do not interpret
        # translated stderr, exit code 1, or any password prompt as success.
        while len(messages) < 4096:
            line = proc.stdout.readline(1024)
            if not line:
                break
            if line == core.READY:
                # This is the single point of dispatch. Never try another
                # privilege provider after this, even on failure or rollback.
                output, _ = proc.communicate(input=data)
                if proc.returncode:
                    reason = output.decode(errors="replace").strip()
                    raise PowerError(reason or tr("Операция прервана. Обновите показания."))
                return True
            messages.extend(line)
        proc.communicate()
        if optional:
            return False
        if proc.returncode == 126:
            raise PowerError(tr("Авторизация отменена."))
        if proc.returncode == 127:
            raise PowerError(tr("Не удалось авторизоваться через Polkit. Проверьте агент рабочего стола."))
        raise PowerError(messages.decode(errors="replace").strip() or tr("Нет ответа системного обработчика."))


def send(payload: dict) -> str:
    if payload.get("layout", {}).get("simulated"):
        raise PowerError(tr("В деморежиме запись на ноутбук отключена."))
    data = (json.dumps(payload, separators=(",", ":")) + "\n").encode("ascii")
    if len(data) > core.MAX_REQUEST:
        raise PowerError(tr("Слишком большой запрос."))
    helper = system_helper()
    # Older installed packages support only the original Russian command.
    english = i18n.language == "en" and b"--request-en" in Path(helper).read_bytes()
    command = [helper, "--request-en" if english else "--request"]
    if os.geteuid() == 0:
        _exchange(command, data)
        return "root"
    if _exchange(["/usr/bin/sudo", "-n", "--", *command], data, optional=True):
        return "sudo"
    _exchange(["/usr/bin/pkexec", "--disable-internal-agent", *command], data)
    return "Polkit"


def snapshot_path(name: str) -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "legion-power" / (name + ".json")


def snapshot(state: State, values: dict[str, int] | None = None) -> dict:
    if state.simulated:
        raise PowerError(tr("Пример нельзя сохранить как настройки ноутбука."))
    if state.mode != "custom" or not state.values():
        raise PowerError(tr("Для сохранения нужен активный Custom и читаемые лимиты."))
    current = state.values()
    if values:
        plan_limits(state, values)
        current.update(values)
    return {"version": 1, "model": state.model, "profile": "custom", "limits": current}


def save(path: Path, state: State, values=None) -> None:
    write_config(path, json.dumps(snapshot(state, values), indent=2) + "\n")


def write_config(path: Path, text: str) -> None:
    """Replace a private user file only after its complete contents are on disk."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as out:
        try:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def load(path: Path, state: State) -> dict[str, int]:
    if not path.is_file():
        raise PowerError(tr("Сохранённые настройки не найдены."))
    with path.open("rb") as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise PowerError(tr("Слишком большой файл настроек."))
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise PowerError(tr("Повреждён файл настроек.")) from exc
    if (type(payload) is not dict or payload.get("version") != 1
            or payload.get("profile") != "custom" or payload.get("model") != state.model):
        raise PowerError(tr("Файл не подходит для этого ноутбука."))
    values = payload.get("limits")
    plan_limits(state, values)
    return values


def preserve(state: State, payload: dict) -> None:
    if not state.simulated and state.mode == "custom" and state.values() and payload["operation"] in ("profile", "limits"):
        save(snapshot_path("previous"), state)
        initial = snapshot_path("initial")
        if not initial.exists():
            save(initial, state)


def describe(state: State, readings: dict[str, float] | None = None) -> str:
    mode = tr(MODES.get(state.mode, state.mode or "недоступен"))
    ac = {True: tr("сеть"), False: tr("батарея"), None: tr("неизвестно")}[state.ac]
    info = [state.product, state.model, state.bios, state.vendor]
    if state.generation and f"Gen {state.generation}" not in state.product:
        info.append(f"Gen {state.generation}")
    rows = ["  ·  ".join(filter(None, info)),
            tr("Профиль Lenovo — {0}  ·  Питание — {1}").format(mode, ac),
            tr("Доступны — ") + (", ".join(state.choices) or tr("нет профилей"))]
    if state.can_connect():
        rows.append(tr("Для подключения доступных драйверов выполните legion-power driver."))
    if state.extra and state.extra_version and not state.simulated:
        rows.append(tr("Модуль legion-power-extra {0} подключён.").format(state.extra_version))
    if state.extra_version == "0.1.0":
        rows.append(tr(UPGRADE_EXTRA))
    if state.simulated:
        rows.insert(0, tr("Демо · изменения действуют только в памяти."))
    if state.device and "custom" not in state.choices:
        rows.append(tr("Драйвер не предлагает профиль Custom."))
    elif state.mode != "custom" or state.ac is not True:
        rows.append(tr("Редактирование лимитов доступно в Custom при питании от сети."))
    if state.mode in core.STANDARD and state.limits:
        rows.append(tr("Штатные лимиты профиля из таблицы BIOS.") if any(v.preset for v in state.limits.values())
                    else tr("Показания Lenovo WMI для активного режима. Только просмотр."))
    if state.mode == "custom" and state.fan_full_speed is not None:
        rows.append(tr("Вентиляторы — максимум") if state.fan_full_speed else tr("Вентиляторы — авто"))
    for key in ATTRS:
        if key not in state.limits:
            continue
        limit = state.limits[key]
        unit = core.unit(key)
        val = "—" if limit.value is None else f"{limit.value} {unit}"
        title, abbr, _ = label_for(key, state.vendor)
        details = []
        if limit.low is not None and limit.high is not None:
            details.append(f"{limit.low}–{limit.high} {unit}")
        if limit.step is not None:
            details.append(tr("шаг {0}").format(limit.step))
        if limit.default is not None:
            details.append(tr("заводское {0}").format(limit.default))
        suffix = tr("  (только чтение) {0}").format(limit.reason) if limit.reason and state.mode not in core.STANDARD else ""
        rows.append(f"{key:11s} {val:>6s}    {', '.join(details)}    {title} · {abbr}{suffix}")
    if state.device and not state.limits:
        rows.append(tr("Драйвер не открыл параметры мощности."))
    for key, value in (readings or {}).items():
        rows.append(tr("{0} — {1:g} Вт").format(tr(DRIVER_LABELS[key]), value))
    return "\n".join(rows)
