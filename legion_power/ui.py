"""GTK frontend. All firmware operations run off the main loop."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import re
import threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from . import client, dashboard, i18n
from .cli import defaults
from .i18n import tr
from .preset_ui import PresetBar
from .core import (CPU, CROSS, GPU, MODES, NEED_AC, STANDARD, THERMAL, Hardware, PowerError,
                   optional, plan_limits, unit)

ICONS = {"low-power": "power-profile-power-saver-symbolic",
         "balanced": "power-profile-balanced-symbolic",
         "performance": "power-profile-performance-symbolic",
         "custom": "preferences-system-symbolic"}

STYLE = b"""
.power-main { padding: 10px 24px 12px; }
.power-footer { padding: 12px 20px; }
.power-heading { font-size: 1.16em; font-weight: 700; }
.power-row { padding: 5px 16px; }
.power-reading { padding: 7px 16px; }
.power-row .caption { font-size: 0.87em; }
.power-row scale { padding: 6px 12px; }
.power-row scale trough, .power-row scale highlight { min-height: 6px; border-radius: 12px; }
.power-row scale highlight { background: var(--accent-bg-color); }
.power-row.changed scale highlight { background: var(--accent-color); }
.changed .power-name { color: var(--accent-color); }
.power-name { font-weight: 550; }
.power-chip { padding: 4px 10px; border-radius: 10px; background: alpha(currentColor,0.07); }
.power-chip.online { color: var(--success-color); background: alpha(var(--success-color), 0.11); }
.power-choice { border-radius: 12px; padding: 12px 10px; background: var(--card-bg-color);
                box-shadow: inset 0 0 0 1px alpha(currentColor,0.11); }
.power-choice:hover { background: alpha(currentColor,0.08); }
.power-choice:checked { background: alpha(var(--accent-bg-color),0.14);
                        box-shadow: inset 0 0 0 2px var(--accent-bg-color); }
.power-choice.low-power image { color: var(--blue-3); }
.power-choice.performance image { color: var(--red-3); }
.power-choice.custom image { color: var(--purple-3); }
.power-panel { border-radius: 14px; background: var(--card-bg-color);
               box-shadow: 0 1px 3px 0 alpha(black,0.10), 0 0 0 1px alpha(currentColor,0.05); }
.power-panel separator { margin: 0 16px; background: alpha(currentColor,0.09); }
.power-note { padding: 11px 16px; }
.power-model { font-size: 0.94em; }
.power-apply { padding-left: 20px; padding-right: 20px; }
.power-preset { margin-top: 4px; }
.preset-buttons > flowboxchild { padding: 0; }
.preset-active { background: alpha(var(--accent-bg-color),0.17); color: var(--accent-color);
                 box-shadow: inset 0 0 0 1px var(--accent-bg-color); border-radius: 9px; }
.power-fans-on { color: var(--accent-color); background: alpha(var(--accent-bg-color),0.17);
                 box-shadow: inset 0 0 0 1px var(--accent-bg-color); }
.power-menu { padding: 6px; }
.power-menu button { padding: 9px 12px; }
"""


def box(vertical=False, spacing=0, **kwargs):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                   spacing=spacing, **kwargs)


def label(text="", *classes, **kwargs):
    item = Gtk.Label(label=text, xalign=0, **kwargs)
    for name in classes:
        item.add_css_class(name)
    return item


def button(text, tip, callback):
    item = Gtk.Button(label=text, tooltip_text=tip, valign=Gtk.Align.CENTER)
    item.connect("clicked", lambda *_: callback())
    return item


def physical_names():
    cpu = ""
    gpu = ""
    for line in optional(Path("/proc/cpuinfo")).splitlines():
        if line.startswith("model name"):
            cpu = line.partition(":")[2].strip().split(" with Radeon")[0]
            break
    for info in Path("/proc/driver/nvidia/gpus").glob("*/information"):
        device = Path("/sys/bus/pci/drivers/nvidia") / info.parent.name
        if optional(device / "power/runtime_status") != "active":
            continue
        for line in optional(info).splitlines():
            if line.startswith("Model:"):
                gpu = line.partition(":")[2].strip().removesuffix(" Laptop GPU")
                break
        if gpu:
            break
    return cpu, gpu


class LimitRow(Gtk.Box):
    def __init__(self, key, limit, enabled, changed, vendor="", order=""):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.add_css_class("power-row")
        self.key, self.limit = key, limit
        self.changed = changed
        self.syncing = False
        title, abbr, tip = client.label_for(key, vendor)
        if order and limit.editable:
            tip += "\n" + tr("Соседние лимиты меняются автоматически, чтобы сохранить порядок {0}.").format(order)
        measure = unit(key)
        source = "DKMS" if limit.source == "extra" else "Linux"
        tip += f"\n{source} · {limit.path.name}"
        if limit.reason:
            tip += f"\n{limit.reason}"
        else:
            tip += tr("\nШаг {0} {1}.").format(limit.step, measure)
            if limit.raw_step and limit.step != limit.raw_step:
                tip += tr(" Шаг драйвера {0} {1} уточнён по списку значений BIOS.").format(limit.raw_step, measure)
            if limit.accepts(limit.default):
                tip += tr(" Заводское значение {0} {1}.").format(limit.default, measure)
        left = box(True, 1, valign=Gtk.Align.CENTER)
        left.set_size_request(197, -1)
        left.set_tooltip_text(tip)
        left.append(label(title, "power-name"))
        detail = abbr
        if limit.low is not None and limit.high is not None:
            detail += f"  ·  {limit.low}–{limit.high} {measure}"
        left.append(label(detail, "caption", "dim-label"))
        self.append(left)
        if not limit.editable:
            self.set_tooltip_text(tip)
            self.append(label(tr("Только чтение"), "dim-label", hexpand=True))
            self.append(label("—" if limit.value is None else f"{limit.value} {measure}", "numeric"))
            return
        maximum = limit.high - (limit.high - limit.low) % limit.step
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, limit.low, maximum, limit.step)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.scale.set_size_request(95, -1)
        self.scale.set_tooltip_text(tip)
        self.scale.set_value(limit.value)
        self.scale.set_increments(limit.step, max(5, limit.step))
        self.spin = Gtk.SpinButton.new_with_range(limit.low, maximum, limit.step)
        self.spin.set_valign(Gtk.Align.CENTER)
        self.spin.set_numeric(True)
        self.spin.set_snap_to_ticks(True)
        self.spin.set_tooltip_text(tip)
        self.spin.set_width_chars(3)
        self.spin.set_alignment(0.5)
        self.spin.set_value(limit.value)
        for widget in (self.scale, self.spin):
            widget.update_property([Gtk.AccessibleProperty.LABEL], [title + ", " + measure])
            widget.set_sensitive(enabled)
            widget.connect("value-changed", self.on_value)
            self.append(widget)
        self.append(label(measure, "dim-label", width_chars=2))

    def set_value(self, n):
        self.syncing = True
        self.spin.set_value(n)
        self.scale.set_value(n)
        self.syncing = False
        if n == self.limit.value:
            self.remove_css_class("changed")
        else:
            self.add_css_class("changed")

    def on_value(self, widget):
        if self.syncing:
            return
        limit = self.limit
        value = limit.low + round((widget.get_value() - limit.low) / limit.step) * limit.step
        if not limit.accepts(value):
            value = limit.value
        self.changed(self.key, value)


class Window(Adw.ApplicationWindow):
    def __init__(self, application, hardware=None, sender=client.send):
        super().__init__(application=application, title="Legion Power", default_width=820, default_height=900)
        self.set_size_request(630, 400)
        self.hw, self.sender = hardware if hardware is not None else Hardware(), sender
        self.state = None
        self.changes = {}
        self.draft = None
        self.queued_action = None
        self.base_mode = "balanced"
        self.named = None
        self.last_preset = None
        self.preset_choice = self.copy_button = None
        self.readings = {}
        self.metrics = {}
        self.busy = False
        self.reading = False
        self.stale = False
        self.closed = False
        self.modes = {}
        self.rows = {}
        self.linked = False
        self.names = ("", "")
        self.main = Adw.ToolbarView()
        self.set_content(self.main)
        self.overlay = Adw.ToastOverlay()
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        clamp = Adw.Clamp(maximum_size=920, tightening_threshold=860)
        self.body = box(True, 9)
        self.body.add_css_class("power-main")
        clamp.set_child(self.body)
        self.scroll.set_child(clamp)
        self.overlay.set_child(self.scroll)
        self.stack = Adw.ViewStack()
        self.monitor = dashboard.Dashboard(self.hw, self.background)
        self.stack.add_titled_with_icon(self.overlay, "power", tr("Питание"), "power-profile-balanced-symbolic")
        self.stack.add_titled_with_icon(self.monitor, "monitor", tr("Мониторинг"), "video-display-symbolic")
        self.main.set_content(self.stack)
        head = Adw.HeaderBar()
        self.header = Adw.WindowTitle(title="Legion Power", subtitle="")
        head.set_title_widget(self.header)
        self.refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=tr("Перечитать профиль и лимиты (Ctrl+R)"))
        self.refresh.connect("clicked", lambda *_: self.fetch(discard=True))
        head.pack_start(self.refresh)
        self.language_button = Gtk.MenuButton()
        self.language_action = Gio.SimpleAction.new_stateful(
            "language", GLib.VariantType.new("s"), GLib.Variant("s", i18n.preference))
        self.language_action.connect("activate", self.change_language)
        self.add_action(self.language_action)
        self.language_menu()
        head.pack_start(self.language_button)
        self.menu = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text=tr("Настройки Custom"))
        self.panel = Gtk.Popover()
        self.menu.set_popover(self.panel)
        head.pack_end(self.menu)
        self.main.add_top_bar(head)
        self.tabs = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE,
                                     halign=Gtk.Align.CENTER)
        self.tabs.add_css_class("monitor-tabs")
        self.main.add_top_bar(self.tabs)
        self.bottom = bottom = box(False, 10)
        bottom.add_css_class("power-footer")
        self.fan_button = button("", "", self.toggle_fans)
        self.fan_button.set_visible(False)
        bottom.append(self.fan_button)
        self.progress = Gtk.Spinner()
        bottom.append(self.progress)
        self.status = label(tr("Чтение параметров…"), hexpand=True, wrap=True)
        self.status.set_max_width_chars(52)
        self.reset = button(tr("Отменить"), tr("Отменить изменения в окне"), self.discard)
        self.apply = button(tr("Применить"), tr("Записать и проверить изменения"), self.commit)
        for control in (self.menu, self.reset, self.apply):
            control.set_visible(False)
        self.apply.add_css_class("suggested-action")
        self.apply.add_css_class("power-apply")
        bottom.append(self.status)
        bottom.append(self.reset)
        bottom.append(self.apply)
        self.main.add_bottom_bar(bottom)
        self.main.set_bottom_bar_style(Adw.ToolbarStyle.RAISED)
        self.stack.connect("notify::visible-child", self.change_page)
        self.connect("close-request", self.close_requested)
        # Programmatic destruction can bypass close-request.
        self.connect("unrealize", lambda *_: self.monitor.stop())
        for key, shortcut, handler in (("read", "<Control>r", self.reload_page),
                                       ("store", "<Control>s", self.save_custom),
                                       ("power", "<Alt>1", lambda: self.show_page("power")),
                                       ("monitor", "<Alt>2", lambda: self.show_page("monitor"))):
            action = Gio.SimpleAction.new(key, None)
            action.connect("activate", lambda *_, cb=handler: cb())
            self.add_action(action)
            application.set_accels_for_action("win." + key, [shortcut])
        self.timer = GLib.timeout_add_seconds(4, self.watch)
        self.fetch()

    def language_menu(self):
        menu = Gio.Menu()
        menu.append(tr("Язык системы"), "win.language::auto")
        menu.append("Русский", "win.language::ru")
        menu.append("English", "win.language::en")
        self.language_button.set_menu_model(menu)
        self.language_button.set_label(i18n.language.upper())
        self.language_button.set_tooltip_text(tr("Язык интерфейса"))

    def change_language(self, action, param):
        code = param.get_string()
        if self.busy or self.closed or code == i18n.preference:
            return
        try:
            i18n.select(code, save=not self.monitor.simulated)
        except (OSError, RuntimeError) as exc:
            self.toast(tr("Не удалось сохранить язык. ") + str(exc))
            return
        action.set_state(param)
        self.language_menu()
        self.stack.get_page(self.overlay).set_title(tr("Питание"))
        self.stack.get_page(self.monitor).set_title(tr("Мониторинг"))
        self.refresh.set_tooltip_text(tr("Перечитать профиль и лимиты (Ctrl+R)"))
        self.menu.set_tooltip_text(tr("Настройки Custom"))
        self.reset.set_label(tr("Отменить"))
        self.reset.set_tooltip_text(tr("Отменить изменения в окне"))
        self.apply.set_label(tr("Применить"))
        self.apply.set_tooltip_text(tr("Записать и проверить изменения"))
        self.monitor.retranslate()
        if self.state is None:
            self.fetch()
            return
        # Rebuild from the cached state. Keep edits, profile and stale guard.
        self.rebuild()
        for key, value in self.changes.items():
            self.rows[key].set_value(value)
        if self.stale:
            self.message(tr("Профиль, питание или лимиты изменились. Обновите показания."), True)
            self.apply.set_sensitive(False)

    def show_page(self, name):
        if not self.busy and not self.queued_action and not self.get_visible_dialog():
            self.stack.set_visible_child_name(name)

    def reload_page(self):
        if self.get_visible_dialog():
            return
        if self.monitor.active:
            self.monitor.poll()
        else:
            self.fetch(discard=True)

    def change_page(self, *_):
        active = self.stack.get_visible_child_name() == "monitor"
        self.bottom.set_visible(not active)
        self.menu.set_visible(bool(not active and self.state and self.state.mode == "custom"
                                   and self.rows and not self.state.simulated))
        self.refresh.set_visible(not active)
        self.monitor.activate(active, self.names)
        if not active and not self.stale:
            self.fetch(automatic=True)

    def close_requested(self, *_):
        if self.busy:
            self.toast(tr("Дождитесь проверки записи."))
            return True
        self.closed = True
        self.monitor.activate(False, self.names)
        self.monitor.stop()
        GLib.source_remove(self.timer)
        return False

    def toast(self, text):
        self.overlay.add_toast(Adw.Toast(title=text, timeout=4, use_markup=False))

    def message(self, text, error=False):
        self.status.set_label(text)
        self.status.set_tooltip_text(text)
        self.status.remove_css_class("error")
        self.status.remove_css_class("dim-label")
        self.status.add_css_class("error" if error else "dim-label")

    def background(self, task, done):
        def worker():
            try:
                result = task()
            except Exception as exc:
                GLib.idle_add(done, None, str(exc))
            else:
                GLib.idle_add(done, result, "")
        threading.Thread(target=worker, daemon=True).start()

    def watch(self):
        if self.closed:
            return False
        if (self.is_active() and not self.monitor.active and not self.busy and not self.reading
                and not self.stale and not self.get_visible_dialog()):
            self.fetch(automatic=True)
        return True

    def fetch(self, *, automatic=False, discard=False, notice="", error=""):
        if self.busy or self.reading or self.closed:
            return
        if discard and not self.stale and self.changes:
            self.discard()
        self.reading = True
        if not automatic:
            self.set_busy(True, tr("Чтение параметров…"))

        def task():
            state = self.hw.state()
            names = self.names if state.simulated or any(self.names) else physical_names()
            return state, names, client.driver_limits(self.hw, state)

        def done(result, problem):
            self.reading = False
            if self.closed:
                return
            if not automatic:
                self.set_busy(False)
            queued, self.queued_action = self.queued_action, None
            if problem:
                self.reflect_profile()
                self.stale = True
                self.body.set_sensitive(False)
                self.fan_button.set_sensitive(False)
                self.apply.set_sensitive(False)
                self.menu.set_sensitive(False)
                self.message(problem + tr(" Нажмите «Обновить»."), True)
                return
            state, self.names, readings = result
            if automatic:
                if self.busy:
                    return
                if queued and state == self.state:
                    self.body.set_sensitive(True)
                    self.sync()
                    self.write(*queued)
                    return
                # The fan switch is independent of the displayed limits, even
                # when changed outside this window while a draft is open.
                if (readings == self.readings and self.state is not None
                        and state == replace(self.state, fan_full_speed=state.fan_full_speed)):
                    self.state = state
                    if queued:
                        self.body.set_sensitive(True)
                        self.reflect_profile()
                        self.sync()
                        self.message(tr("Показания изменились. Повторите действие."), True)
                    else:
                        self.sync_fans()
                        if self.named:
                            self.named.sync_file()
                    return
                if self.changes:
                    self.reflect_profile()
                    self.stale = True
                    self.body.set_sensitive(False)
                    self.fan_button.set_sensitive(False)
                    self.apply.set_sensitive(False)
                    self.menu.set_sensitive(False)
                    self.message(tr("Профиль, питание или лимиты изменились. Обновите показания."), True)
                    return
            self.state = state
            self.readings = readings
            self.stale = False
            self.body.set_sensitive(True)
            self.changes.clear()
            self.rebuild()
            self.restore_draft()
            if queued:
                self.message(tr("Показания изменились. Повторите действие."), True)
            if error:
                self.message(error, True)
            if notice:
                self.toast(notice)
        self.background(task, done)

    def set_busy(self, busy, text=""):
        self.busy = busy
        self.tabs.set_sensitive(not busy)
        self.language_button.set_sensitive(not busy)
        self.progress.set_visible(busy)
        self.progress.set_spinning(busy)
        self.refresh.set_sensitive(not busy)
        for widget in (self.body, self.menu, self.reset, self.apply, self.fan_button):
            widget.set_sensitive(not busy)
        if busy:
            self.message(text)

    def note(self, text, action=None):
        bar = box(False, 14)
        bar.add_css_class("power-panel")
        bar.add_css_class("power-note")
        bar.append(label(text, hexpand=True, wrap=True))
        if action:
            bar.append(action)
        self.body.append(bar)

    def heading(self, text, model=""):
        line = box(False, 8)
        line.append(label(text, "power-heading"))
        if model:
            line.set_margin_top(6)
            name = label(model, "dim-label", "power-model", hexpand=True)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_xalign(1)
            line.append(name)
        self.body.append(line)
        return line

    def group(self, title, model, keys):
        keys = [k for k in keys if k in self.state.limits]
        if not keys:
            return
        self.heading(title, model or " ")
        card = box(True)
        card.add_css_class("power-panel")
        orders = {}
        for stages in self.state.cpu_ladders():
            if len(stages) > 1 and stages[0] in keys:
                order = " ≤ ".join(client.label_for(k, self.state.vendor)[1] for k in stages)
                orders.update(dict.fromkeys(stages, order))
        for index, key in enumerate(keys):
            if index:
                card.append(Gtk.Separator())
            item = LimitRow(key, self.state.limits[key], self.can_edit(), self.on_change,
                            self.state.vendor, orders.get(key, ""))
            self.rows[key] = item
            card.append(item)
        self.body.append(card)
        self.cards.append(card)

    def reading_group(self, title, rows, model=""):
        if not rows:
            return
        self.heading(title, model or " ")
        card = box(True)
        card.add_css_class("power-panel")
        for index, (key, name, abbreviation, value) in enumerate(rows):
            if index:
                card.append(Gtk.Separator())
            line = box(False, 10)
            line.add_css_class("power-reading")
            line.append(label(name, "power-name"))
            line.append(label(abbreviation, "dim-label", "caption", hexpand=True))
            number = label(value, "numeric", "heading")
            self.metrics[key] = number
            line.append(number)
            card.append(line)
        self.body.append(card)

    def standard_limits(self):
        state = self.state
        if self.readings:
            self.reading_group(tr("Действующие лимиты"), [
                (key, tr(client.DRIVER_LABELS[key]), "", tr("{0:g} Вт").format(value))
                for key, value in self.readings.items()], tr("По данным драйверов"))
        if state.limits:
            if any(v.preset for v in state.limits.values()):
                self.note(tr("Штатные значения BIOS для профиля «{0}». При работе от батареи и под нагрузкой "
                             "фактические лимиты могут отличаться.").format(tr(MODES[state.mode])))
            else:
                self.note(tr("Значения Lenovo WMI в активном профиле. Драйвер может возвращать общие настройки для разных режимов. Редактирование доступно в Custom."))
        elif not self.readings:
            self.note(tr("Драйвер не сообщает лимиты этого режима. Настройки Custom здесь не показываются."))
        for title, model, keys in ((tr("Процессор"), self.names[0], CPU + CROSS),
                                   (tr("Видеокарта"), self.names[1], GPU),
                                   (tr("Температурные пороги"), "", THERMAL)):
            rows = []
            for key in keys:
                limit = state.limits.get(key)
                if limit is None or limit.value is None:
                    continue
                name, abbr, _ = client.label_for(key, state.vendor)
                rows.append((key, name, abbr, f"{limit.value} {unit(key)}"))
            self.reading_group(title, rows, model)

    def build_presets(self):
        state = self.state
        self.base_modes = [m for m in state.choices if m in STANDARD]
        available = [m for m in self.base_modes if state.presets.get(m)]
        if not available:
            return
        if self.base_mode not in available:
            self.base_mode = available[0]
        bar = box(False, 9)
        bar.add_css_class("power-preset")
        title = tr("Взять за основу")
        bar.append(label(title, "power-name"))
        choice = self.preset_choice = Gtk.DropDown.new_from_strings([tr(MODES[m]) for m in self.base_modes])
        choice.set_selected(self.base_modes.index(self.base_mode))
        choice.update_property([Gtk.AccessibleProperty.LABEL], [title])
        choice.set_tooltip_text(tr("Выбор здесь не переключает активный профиль."))
        bar.append(choice)
        self.copy_button = button(tr("Скопировать"), "", self.copy_preset)
        bar.append(self.copy_button)
        self.preset_hint = label("", "dim-label", "caption", hexpand=True)
        self.preset_hint.set_xalign(1)
        self.preset_hint.set_ellipsize(Pango.EllipsizeMode.END)
        bar.append(self.preset_hint)
        self.body.append(bar)
        choice.connect("notify::selected", self.select_preset)
        self.select_preset(choice)

    def select_preset(self, choice, *_):
        index = choice.get_selected()
        if choice != self.preset_choice or index >= len(self.base_modes):
            return
        self.base_mode = self.base_modes[index]
        count = len(self.state.presets.get(self.base_mode, {}))
        self.copy_button.set_sensitive(bool(count and self.can_edit()))
        if count:
            hint = tr("Из BIOS · {0} из {1}").format(count, len(self.state.values()))
            tip = tr("Перенести доступные лимиты и пороги в Custom. Запись произойдёт только после «Применить».")
        else:
            hint = tr("Нет данных BIOS")
            tip = tr("Для этого профиля нет доступных значений BIOS.")
        self.preset_hint.set_text(hint)
        self.preset_hint.set_tooltip_text(tip)
        self.copy_button.set_tooltip_text(tip)

    def copy_preset(self):
        if self.busy or self.monitor.active or not self.can_edit():
            return
        try:
            changes = client.copy_profile(self.state, self.base_mode, self.changes)
        except PowerError as exc:
            self.message(str(exc), True)
            return
        self.show_preview(changes)
        if len(self.state.presets[self.base_mode]) < len(self.state.values()):
            self.toast(tr("Скопированы только доступные параметры. Остальные оставлены без изменений."))
        else:
            self.toast(tr("Проверьте значения и нажмите «Применить»") if changes else tr("Значения уже установлены"))

    def sync_fans(self):
        state = self.state
        visible = state.mode == "custom" and state.fan_full_speed is not None
        self.fan_button.set_visible(visible)
        self.fan_button.set_sensitive(visible and self.can_edit() and not self.busy)
        if not visible:
            return
        if state.fan_full_speed:
            self.fan_button.add_css_class("power-fans-on")
            self.fan_button.set_label(tr("Максимум · Вернуть авто"))
            tip = tr("Вентиляторы работают на максимуме. Нажмите, чтобы сразу вернуть автоматическое управление.")
        else:
            self.fan_button.remove_css_class("power-fans-on")
            self.fan_button.set_label(tr("Вентиляторы на максимум"))
            tip = tr("Сразу включить максимальные обороты обоих вентиляторов. Правки лимитов останутся в окне.")
        self.fan_button.set_tooltip_text(tip if state.ac is True else tr("Подключите блок питания."))

    def toggle_fans(self):
        if self.can_edit() and self.state.fan_full_speed is not None:
            self.write("fan", not self.state.fan_full_speed)

    def rebuild(self):
        state = self.state
        while child := self.body.get_first_child():
            self.body.remove(child)
        self.modes.clear()
        self.rows.clear()
        self.metrics.clear()
        self.named = None
        self.preset_choice = self.copy_button = None
        self.cards = []
        identity = [state.product or state.model, state.vendor]
        if state.generation and f"Gen {state.generation}" not in state.product:
            identity.append(f"Gen {state.generation}")
        self.header.set_subtitle("  ·  ".join(filter(None, identity)))
        self.header.set_tooltip_text(f"{state.model} · BIOS {state.bios}")
        if state.simulated:
            self.header.set_title(tr("Legion Power  ·  Демо"))
            self.set_title(tr("Legion Power  ·  Демо"))
            self.note(tr("Деморежим. Изменения действуют только в этом окне и исчезнут при закрытии."))
            self.apply.set_tooltip_text(tr("Применить к примеру в памяти"))
            self.menu.set_visible(False)
        title = self.heading(tr("Профиль питания"))
        title.append(box(hexpand=True))
        supply = box(False, 6, valign=Gtk.Align.CENTER)
        supply.add_css_class("power-chip")
        if state.ac is True:
            supply.add_css_class("online")
        supply.append(Gtk.Image(icon_name="ac-adapter-symbolic" if state.ac else "battery-good-symbolic"))
        supply.append(label({True: tr("От сети"), False: tr("От батареи"), None: tr("Питание неизвестно")}[state.ac],
                            "caption-heading"))
        title.append(supply)
        if not state.device or not state.mode:
            if state.can_load:
                connect = button(tr("Подключить"), tr("Загрузить lenovo_wmi_gamezone до перезагрузки"),
                                 lambda: self.write("load", None))
                connect.add_css_class("suggested-action")
                self.note(tr("Lenovo GameZone отключён. Подключение действует до перезагрузки и не меняет настройки запуска."), connect)
            else:
                self.note(tr("Нет доступа к профилям GameZone. Проверьте драйвер lenovo_wmi_gamezone."))
        else:
            strip = box(False, 8)
            first = None
            self.linked = True
            for key in state.choices:
                name = tr(MODES[key])
                choice = Gtk.ToggleButton(hexpand=True)
                choice.add_css_class("power-choice")
                choice.add_css_class(key)
                if first is None:
                    first = choice
                else:
                    choice.set_group(first)
                inner = box(False, 7, halign=Gtk.Align.CENTER)
                inner.append(Gtk.Image(icon_name=ICONS[key]))
                inner.append(label(name))
                choice.set_child(inner)
                choice.set_active(key == state.mode)
                choice.connect("toggled", self.on_mode, key)
                self.modes[key] = choice
                strip.append(choice)
            self.linked = False
            self.body.append(strip)
        if state.device and state.mode and state.can_connect():
            self.note(tr("Можно подключить дополнительные параметры питания до перезагрузки."),
                      button(tr("Подключить"), tr("Загрузить доступные модули Lenovo"), lambda: self.write("load", None)))
        if state.extra_version == "0.1.0":
            self.note(tr(client.UPGRADE_EXTRA))
        if state.device and state.mode in STANDARD:
            self.standard_limits()
            if "custom" not in state.choices:
                self.note(tr("Драйвер не предлагает профиль Custom."))
        elif state.device and state.mode == "custom" and "custom" in state.choices:
            if not state.simulated and state.values() and state.model:
                self.named = PresetBar(self)
                self.named.set_sensitive(self.can_edit())
                self.body.append(self.named)
            self.build_presets()
            if state.ac is not True:
                self.note(tr("Подключите блок питания, чтобы менять лимиты в Custom."))
            if not state.limits and not state.can_connect():
                self.note(tr("Драйвер Lenovo не открыл параметры мощности для этого ноутбука."))
            multiple = any(k in state.limits for k in CROSS[1:])
            self.group(tr("Процессор"), self.names[0], CPU if multiple else (*CPU, "cross"))
            if multiple:
                self.group(tr("Совместная нагрузка"), "CPU + GPU", CROSS)
            self.group(tr("Видеокарта"), self.names[1], GPU)
            self.group(tr("Температурные пороги"), tr("Начало ограничения мощности"), THERMAL)
        elif state.device and state.mode:
            self.note(tr("Для этого режима управление лимитами недоступно."))
        if not state.simulated and state.mode == "custom":
            self.build_menu()
        self.sync()

    def build_menu(self):
        actions = box(True, 1)
        actions.add_css_class("power-menu")
        def entry(title, func, enabled=True):
            def choose():
                self.panel.popdown()
                func()
            item = button(title, title, choose)
            item.add_css_class("flat")
            item.get_child().set_xalign(0)
            item.set_sensitive(enabled)
            actions.append(item)
        entry(tr("Сохранить пресет  ·  Ctrl+S"), self.save_custom,
              bool(self.named and self.named.save_button.get_sensitive()))
        for key, text in (("saved", tr("Мой набор")), ("previous", tr("До последнего изменения")),
                          ("initial", tr("Исходные лимиты"))):
            path = client.snapshot_path(key)
            if key == "saved" and not path.is_file():
                continue
            entry(text, lambda p=path: self.preview(p), path.is_file())
        actions.append(Gtk.Separator())
        entry(tr("Заводские лимиты"), lambda: self.preview(None))
        self.panel.set_child(actions)

    def can_edit(self):
        return bool(self.state and self.state.editing and not self.stale)

    def save_custom(self):
        if self.named and not self.get_visible_dialog():
            self.named.new()

    def preview(self, path):
        if self.busy or not self.can_edit() or self.state.simulated:
            return
        try:
            values = client.load(path, self.state) if path else defaults(self.state)
            self.show_preview(plan_limits(self.state, values))
            self.toast(tr("Проверьте значения и нажмите «Применить»") if self.changes else tr("Значения уже установлены"))
        except (OSError, PowerError) as exc:
            self.message(str(exc), True)

    def show_preview(self, changes):
        self.changes = changes
        for key, row in self.rows.items():
            if row.limit.editable:
                row.set_value(changes.get(key, row.limit.value))
        self.sync()

    def on_change(self, key, value):
        try:
            draft = client.edit_limit(self.state, self.changes, key, value)
        except PowerError as exc:
            self.rows[key].set_value(self.changes.get(key, self.state.limits[key].value))
            self.message(str(exc), True)
            return
        # Always resync the active control (step rounding or a fixed neighbour).
        # Leave unrelated numeric fields alone while the user is typing.
        for k in self.rows:
            if k == key or self.changes.get(k) != draft.get(k):
                self.rows[k].set_value(draft.get(k, self.state.limits[k].value))
        self.changes = draft
        self.sync()

    def on_mode(self, widget, key):
        if self.linked or not widget.get_active():
            return
        if key == self.state.mode:
            return
        if self.busy or self.stale or not widget.get_sensitive():
            self.reflect_profile()
            return
        self.write("profile", key)

    def reflect_profile(self):
        self.linked = True
        for key, item in self.modes.items():
            item.set_active(key == self.state.mode)
        self.linked = False

    def restore_draft(self):
        if self.draft is None or not self.can_edit():
            return
        old, changes = self.draft
        self.draft = None
        state = self.state
        if (state.model != old.model or state.bios != old.bios
                or any(k not in self.rows or not state.limits[k].editable
                       or not state.limits[k].accepts(n)
                       or state.layout()["limits"][k] != old.layout()["limits"][k]
                       for k, n in changes.items())):
            self.toast(tr("Набор параметров изменился. Черновик сброшен."))
            return
        for key, value in changes.items():
            if value != state.limits[key].value:
                self.changes[key] = value
                self.rows[key].set_value(value)
        self.sync()
        if self.changes:
            self.toast(tr("Черновик Custom восстановлен. Проверьте изменения перед применением."))

    def sync(self):
        state = self.state
        self.sync_fans()
        dirty = bool(self.changes)
        for key, choice in self.modes.items():
            supported = state.profile_writable and key in state.choices
            needs_ac = key in NEED_AC and state.ac is not True
            choice.set_sensitive(supported and not needs_ac)
            if not supported:
                tip = tr("Драйвер не разрешает смену профиля.")
            elif needs_ac:
                tip = tr("Подключите блок питания.")
            elif dirty:
                tip = tr("Переключить сейчас. Правки Custom останутся в окне без применения.")
            else:
                tip = tr("Активный профиль") if key == state.mode else tr("Переключить сразу")
            choice.set_tooltip_text(tip)
        custom = bool(state.mode == "custom" and self.rows)
        self.menu.set_visible(custom and not state.simulated and not self.monitor.active)
        self.menu.set_sensitive(not state.simulated and self.can_edit() and bool(state.values()))
        self.reset.set_visible(custom)
        self.apply.set_visible(custom)
        self.reset.set_sensitive(dirty)
        self.apply.set_sensitive(dirty and self.can_edit())
        title = tr(MODES.get(state.mode, state.mode or "Недоступен"))
        if dirty:
            try:
                plan_limits(state, self.changes)
                if len(self.changes) == 1:
                    key, n = next(iter(self.changes.items()))
                    self.message(f"{tr(client.LABELS[key][0])}   {state.limits[key].value} → {n} {unit(key)}")
                else:
                    self.message(tr("Изменено лимитов — {0}").format(len(self.changes)))
            except PowerError as exc:
                self.message(str(exc), True)
                self.apply.set_sensitive(False)
        elif not state.device or not state.mode:
            self.message(tr("Профиль Lenovo недоступен."))
        elif state.mode == "custom":
            total = len(state.limits)
            available = len(state.values()) if state.editing else 0
            if not total:
                self.message(tr("Custom активен  ·  Параметры мощности не обнаружены"))
            elif not available:
                self.message(tr("Custom активен  ·  Только просмотр"))
            else:
                self.message(tr("Custom активен  ·  Доступно для настройки {0} из {1}").format(available, total))
        else:
            suffix = tr("  ·  В окне сохранён черновик Custom") if self.draft else tr("  ·  Только просмотр")
            self.message(tr("Активный профиль — {0}{1}").format(title, suffix))

    def discard(self):
        if self.busy:
            return
        if self.stale:
            self.fetch()
            return
        self.changes.clear()
        self.reflect_profile()
        for row in self.rows.values():
            if row.limit.editable:
                row.set_value(row.limit.value)
        self.sync()

    def commit(self):
        if self.can_edit() and self.changes:
            self.write("limits", self.changes.copy())

    def write(self, op, data, *, quick=False):
        if self.monitor.active or self.busy or self.stale or self.queued_action:
            return
        if self.reading:
            if op in ("profile", "fan") or quick:
                self.queued_action = op, data
                self.body.set_sensitive(False)
                self.fan_button.set_sensitive(False)
                self.apply.set_sensitive(False)
                self.reset.set_sensitive(False)
            else:
                self.toast(tr("Идёт чтение. Повторите после обновления."))
            return
        try:
            payload = client.request(self.state, op, data)
            if not self.state.simulated and op != "fan":
                client.preserve(self.state, payload)
        except (PowerError, OSError) as exc:
            self.reflect_profile()
            self.message(str(exc), True)
            return
        message = tr("Переключение на «{0}»…").format(tr(MODES[data])) if op == "profile" else tr("Проверка изменений…")
        if op == "fan":
            message = tr("Переключение вентиляторов…")
        self.set_busy(True, tr("Обновление примера…") if self.state.simulated else message)

        def done(_, error):
            self.set_busy(False)
            if error:
                self.reflect_profile()
                self.sync()
                self.message(error, True)
                self.fetch(automatic=True)
                return
            if op == "fan":
                # The helper already verified the dedicated switch. Keep all
                # spin buttons, even unfinished edits, and validate on refresh.
                self.state = replace(self.state, fan_full_speed=data)
                self.sync()
                self.toast(tr("Вентиляторы — максимум") if data else tr("Вентиляторы — авто"))
                self.fetch(automatic=True)
                return
            if op == "profile" and self.state.mode == "custom" and self.changes:
                self.draft = self.state, self.changes.copy()
            notice = {"limits": tr("Лимиты применены и проверены"), "load": tr("Драйвер подключён")}.get(op, "")
            if notice and self.state.simulated:
                notice = tr("Изменения применены к примеру")
            self.fetch(notice=notice)
        self.background(lambda: self.sender(payload), done)


def load_style():
    style = Gtk.CssProvider()
    css = STYLE + dashboard.STYLE
    if Gtk.get_minor_version() < 16 or Adw.get_minor_version() < 6:
        # GTK 4.14 / Adwaita 1.5 use named colors, e.g. @accent_bg_color.
        css = re.sub(rb"var\(--([a-z0-9-]+)\)",
                     lambda match: b"@" + match[1].replace(b"-", b"_"), css)
    style.load_from_data(css)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def launch(demo=None):
    if not Gdk.Display.get_default():
        raise PowerError(tr("Нет графического сеанса. Для диагностики выполните legion-power status."))
    if demo is None:
        application = Adw.Application(application_id="local.legionpower.LegionPower")
    else:
        application = Adw.Application(application_id="local.legionpower.Demo",
                                      flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(app):
        view = app.get_active_window()
        if not view:
            load_style()
            view = Window(app) if demo is None else Window(app, demo, demo.send)
        view.present()
    application.connect("activate", activate)
    return application.run(["legion-power"])
