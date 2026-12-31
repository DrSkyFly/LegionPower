from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from . import __version__, client, i18n, presets
from .i18n import tr
from .core import Hardware, INTEL_NAMES, MODES, PowerError
from .demo import Demo, SAMPLES, from_report, sample


class LocalizedHelp(argparse.HelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None):
        super().add_usage(usage, actions, groups, tr("Использование: ") if prefix is None else prefix)


class ArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs, formatter_class=LocalizedHelp, add_help=False)
        self._positionals.title = tr("Позиционные аргументы")
        self._optionals.title = tr("Параметры")
        self.add_argument("-h", "--help", action="help", help=tr("показать справку и выйти"))


def select_language(prog):
    """Choose the language before argparse constructs the help text."""
    early = argparse.ArgumentParser(add_help=False, allow_abbrev=False, prog=prog)
    early.add_argument("--lang", choices=i18n.OPTIONS)
    options, _ = early.parse_known_args()
    if options.lang:
        i18n.select(options.lang)


def parser() -> argparse.ArgumentParser:
    p = ArgumentParser(prog="legion-power", description=tr("Профили Lenovo и мощность Custom"),
                       allow_abbrev=False)
    p.add_argument("--lang", choices=i18n.OPTIONS, help=tr("язык для этого запуска"))
    p.add_argument("--version", action="version", version=f"Legion Power {__version__}",
                   help=tr("показать версию приложения"))
    cmds = p.add_subparsers(dest="cmd")
    cmds.add_parser("gui", help=tr("открыть окно"))
    cmds.add_parser("status", help=tr("прочитать профиль и лимиты")).add_argument("--json", action="store_true")
    monitor = cmds.add_parser("monitor", help=tr("прочитать температуры, мощность, частоты и обороты"))
    monitor.add_argument("--json", action="store_true", help=tr("выводить JSON"))
    monitor.add_argument("--watch", action="store_true", help=tr("обновлять раз в секунду до Ctrl+C"))
    cmds.add_parser("report", help=tr("вывести локальный отчёт о возможностях без серийного номера"))
    cmds.add_parser("auth-check", help=tr("проверить sudo или Polkit без обращения к прошивке"))
    demo = cmds.add_parser("demo", help=tr("деморежим без доступа к ноутбуку"))
    source = demo.add_mutually_exclusive_group()
    source.add_argument("sample", nargs="?", choices=SAMPLES, help=tr("пример, по умолчанию intel-10"))
    source.add_argument("--report", metavar="FILE", type=Path, help=tr("открыть локальный отчёт"))
    output = demo.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help=tr("показать пример в JSON без окна"))
    output.add_argument("--text", action="store_true", help=tr("показать пример в терминале"))
    cmds.add_parser("driver", help=tr("подключить доступные драйверы Lenovo до перезагрузки"))
    fan = cmds.add_parser("fans", help=tr("включить максимум или вернуть автоматику вентиляторов в Custom"))
    fan.add_argument("speed", choices=("max", "auto"))
    fan.add_argument("--dry-run", action="store_true", help=tr("только проверить, без записи"))
    cmds.add_parser("probe", help=tr("снизить SPL/PL1 на шаг, проверить и вернуть исходное значение"))
    cmds.add_parser("save", help=tr("сохранить Custom в JSON")).add_argument("file", type=Path)
    named = cmds.add_parser("preset", help=tr("мои пресеты Custom"))
    actions = named.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help=tr("показать сохранённые пресеты"))
    create = actions.add_parser("save", help=tr("сохранить текущие лимиты под новым именем"))
    apply = actions.add_parser("apply", help=tr("применить сохранённый пресет"))
    for action in (create, apply):
        action.add_argument("name", metavar=tr("НАЗВАНИЕ"))
    apply.add_argument("--dry-run", action="store_true", help=tr("только проверить, без записи"))
    for name in ("profile", "set", "restore", "defaults"):
        sub = cmds.add_parser(name, help={"profile": tr("переключить профиль Lenovo"),
                                        "set": tr("задать мощность (Вт), порог CPU/GPU (°C) или Tau (с)"),
                                        "restore": tr("загрузить лимиты из JSON"),
                                        "defaults": tr("заводские лимиты Custom")}[name])
        sub.add_argument("--dry-run", action="store_true", help=tr("только проверить, без записи"))
        if name == "profile":
            sub.add_argument("mode", choices=MODES)
        if name == "restore":
            sub.add_argument("file", type=Path)
        if name == "set":
            sub.add_argument("pairs", metavar=tr("ключ=число"), nargs="+",
                             help=tr("ключи из status, также принимаются pl1–pl4 и pl1_cl–pl4_cl"))
    return p


def parse_pairs(pairs: list[str]) -> dict[str, int]:
    result = {}
    aliases = {name: key for key, name in INTEL_NAMES.items()}
    for pair in pairs:
        key, separator, raw = pair.partition("=")
        key = aliases.get(key.lower(), key.lower())
        if not separator or not raw.isascii() or not raw.isdecimal() or key in result:
            raise PowerError(tr("Ожидается имя=число без повторов. Получено {0!r}.").format(pair))
        result[key] = int(raw)
    return result


def defaults(state):
    return {k: v.default for k, v in state.limits.items() if v.editable and v.accepts(v.default)}


def run(args) -> int:
    if args.lang:
        i18n.select(args.lang)
    if args.cmd == "monitor":
        from .monitor import run_cli
        return run_cli(args.json, args.watch)
    if args.cmd == "auth-check":
        method = client.send({"operation": "auth-check"})
        print(tr("Авторизация прошла через {0}. Профиль и лимиты не менялись.").format(method))
        return 0
    demo = None
    if args.cmd == "demo":
        state = from_report(args.report) if args.report else sample(args.sample or "intel-10")
        if args.json or args.text:
            print(json.dumps(client.status(state), indent=2, ensure_ascii=False)
                  if args.json else client.describe(state))
            return 0
        demo = Demo(state, examples=args.report is None)
    if args.cmd in (None, "gui", "demo"):
        if os.geteuid() == 0:
            raise PowerError(tr("Запускайте окно от обычного пользователя."))
        from .ui import launch
        return launch(demo)
    hw = Hardware()
    state = hw.state()
    if args.cmd == "report":
        print(json.dumps(client.report(state, hw.release), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "status":
        readings = client.driver_limits(hw, state)
        if args.json:
            print(json.dumps(client.status(state) | {"driver_limits_w": readings}, indent=2, ensure_ascii=False))
        else:
            print(client.describe(state, readings))
        return 0
    if args.cmd == "save":
        if args.file.exists():
            raise PowerError(tr("Файл существует. Выберите другое имя."))
        client.save(args.file, state)
        print(tr("Настройки сохранены в {0}").format(args.file))
        return 0
    if args.cmd == "preset":
        if os.geteuid() == 0:
            raise PowerError(tr("Запускайте команды пресетов от обычного пользователя."))
        if args.action == "list":
            items = presets.available(state)
            if not items:
                print(tr("Нет сохранённых пресетов."))
            for item in items:
                active = state.mode == "custom" and state.values() == item.limits
                print("*" if active else " ", item.name)
            return 0
        if args.action == "save":
            item = presets.save(state, args.name)
            print(tr("Пресет «{0}» сохранён.").format(item.name))
            return 0
        data = presets.find(state, args.name).plan(state)
        if not data:
            print(tr("Значения уже установлены."))
            return 0
        payload = client.request(state, "limits", data)
    elif args.cmd == "driver":
        if not state.can_connect():
            if not state.device:
                raise PowerError(tr("Нет видимого устройства GameZone для подключения."))
            print(tr("GameZone подключён. Других доступных модулей не обнаружено."))
            return 0
        payload = client.request(state, "load")
    elif args.cmd == "probe":
        name = client.label_for("spl", state.vendor)[1]
        if "spl" not in state.values():
            raise PowerError(tr("Лимит {0} недоступен.").format(name))
        old = state.limits["spl"]
        lower = old.value - old.step
        payload = client.request(state, "probe", {"spl": lower})
        client.send(payload)
        final = hw.state()
        if final.mode != "custom" or final.values() != state.values():
            raise PowerError(tr("Итоговые лимиты не совпадают с исходными."))
        print(tr("Прошивка подтвердила {0} {1} → {2} → {3} Вт. Профиль Custom и прочие доступные лимиты сохранены.").format(name, old.value, lower, old.value))
        return 0
    elif args.cmd == "fans":
        enabled = args.speed == "max"
        if state.fan_full_speed is enabled:
            print(tr("Этот режим вентиляторов уже включён."))
            return 0
        payload = client.request(state, "fan", enabled)
    elif args.cmd == "profile":
        if state.mode == args.mode:
            print(tr("Профиль уже включён."))
            return 0
        payload = client.request(state, "profile", args.mode)
    else:
        if args.cmd == "set":
            data = parse_pairs(args.pairs)
        elif args.cmd == "restore":
            data = client.load(args.file, state)
        else:
            data = defaults(state)
        if data and all(k in state.values() and type(v) is int and state.values()[k] == v
                        for k, v in data.items()) and state.mode == "custom":
            print(tr("Значения уже установлены."))
            return 0
        payload = client.request(state, "limits", data)
    if getattr(args, "dry_run", False):
        print(tr("Проверено без записи."), payload["data"])
        return 0
    if os.geteuid() != 0:
        client.preserve(state, payload)
    client.send(payload)
    updated = hw.state()
    print(client.describe(updated, client.driver_limits(hw, updated)))
    return 0


def main():
    try:
        select_language("legion-power")
        return run(parser().parse_args())
    except (OSError, ValueError, PowerError) as exc:
        print(f"Legion Power — {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
