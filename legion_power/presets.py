"""Named Custom presets. Only the unprivileged client sees names or files."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import fcntl
import json
import os
from pathlib import Path
import unicodedata

from . import client
from .core import ATTRS, PowerError, State, plan_limits
from .i18n import tr

MAX_NAME = 40
MAX_BYTES = 1024 * 1024


def clean_name(name: str) -> str:
    name = unicodedata.normalize("NFC", name.strip())
    if not name or len(name) > MAX_NAME or not name.isprintable():
        raise PowerError(tr("Введите название от 1 до 40 символов."))
    return name


@dataclass(frozen=True)
class Preset:
    name: str
    model: str
    limits: dict[str, int]

    def plan(self, state: State) -> dict[str, int]:
        # A quick switch must never silently omit or inherit a limit.
        if self.model != state.model or state.simulated:
            raise PowerError(tr("Пресет не подходит для этого ноутбука."))
        if not state.editing:
            raise PowerError(tr("Подключите блок питания и включите Custom."))
        if self.limits.keys() != state.values().keys():
            raise PowerError(tr("Доступные лимиты изменились. Проверьте настройки и обновите пресет."))
        return plan_limits(state, self.limits)


def _read(path: Path) -> list[Preset]:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise PowerError(tr("Не удалось открыть файл пресетов."))
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return []
    if len(raw) > MAX_BYTES:
        raise PowerError(tr("Слишком большой файл пресетов."))
    try:
        data = json.loads(raw)
        if (type(data) is not dict or set(data) != {"version", "presets"}
                or type(data["version"]) is not int or data["version"] != 1
                or type(data["presets"]) is not list):
            raise ValueError
        result = []
        seen = set()
        for row in data["presets"]:
            if type(row) is not dict or set(row) != {"name", "model", "limits"}:
                raise ValueError
            item = Preset(**row)
            if (not isinstance(item.model, str) or not item.model or not item.model.isprintable()
                    or not isinstance(item.name, str) or clean_name(item.name) != item.name
                    or type(item.limits) is not dict or not item.limits
                    or any(k not in ATTRS or type(n) is not int or not 0 <= n <= 500
                           for k, n in item.limits.items())):
                raise ValueError
            identity = (item.model, item.name.casefold())
            if identity in seen:
                raise ValueError
            seen.add(identity)
            result.append(item)
        return result
    except (ValueError, RecursionError, PowerError) as exc:
        raise PowerError(tr("Проверьте файл presets.json. Он повреждён или имеет неизвестный формат.")) from exc


def available(state: State) -> list[Preset]:
    if state.simulated:
        return []
    return [p for p in _read(client.snapshot_path("presets")) if p.model == state.model]


def find(state: State, name: str) -> Preset:
    key = clean_name(name).casefold()
    for item in available(state):
        if item.name.casefold() == key:
            return item
    raise PowerError(tr("Пресет не найден. Обновите список."))


def _update(old: Preset | None, new: Preset | None) -> None:
    # Serialize edits from the GUI and CLI. Names never become path components.
    path = client.snapshot_path("presets")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        items = _read(path)
        if old is not None and old not in items:
            raise PowerError(tr("Пресет изменился. Обновите список."))
        if new is not None and any(p != old and p.model == new.model
                                   and p.name.casefold() == new.name.casefold() for p in items):
            raise PowerError(tr("Такой пресет уже есть. Выберите другое название."))
        if old is None:
            items.append(new)
        elif new is None:
            items.remove(old)
        else:
            items[items.index(old)] = new
        data = {"version": 1, "presets": [asdict(item) for item in items]}
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise PowerError(tr("Слишком большой файл пресетов."))
        client.write_config(path, text)
    finally:
        os.close(directory)


def save(state: State, name: str, changes: dict[str, int] | None = None,
         *, previous: Preset | None = None) -> Preset:
    if not state.model or not state.model.isprintable() or (previous and previous.model != state.model):
        raise PowerError(tr("Пресет не подходит для этого ноутбука."))
    item = Preset(clean_name(name), state.model, client.snapshot(state, changes)["limits"])
    item.plan(state)
    _update(previous, item)
    return item


def rename(item: Preset, name: str) -> Preset:
    updated = replace(item, name=clean_name(name))
    _update(item, updated)
    return updated


def delete(item: Preset) -> None:
    _update(item, None)
