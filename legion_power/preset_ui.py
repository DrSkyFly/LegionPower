"""Named preset controls for the Custom editor."""
from __future__ import annotations

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango

from . import client, presets
from .core import ATTRS, PowerError, unit
from .i18n import tr


class PresetBar(Gtk.Box):
    """Keep local library operations separate from the window's verified writes."""

    def __init__(self, owner):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.owner = owner
        self.add_css_class("power-preset")
        title = Gtk.Label(label=tr("Мои пресеты"), valign=Gtk.Align.START)
        title.set_size_request(-1, 34)
        title.add_css_class("power-name")
        self.append(title)
        self.empty = Gtk.Label(hexpand=True, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.empty.add_css_class("dim-label")
        self.empty.add_css_class("caption")
        self.append(self.empty)
        self.flow = Gtk.FlowBox(min_children_per_line=1, max_children_per_line=12, row_spacing=6,
                                column_spacing=6, selection_mode=Gtk.SelectionMode.NONE,
                                hexpand=True, halign=Gtk.Align.START)
        self.flow.add_css_class("preset-buttons")
        self.append(self.flow)
        self.save_button = Gtk.Button(valign=Gtk.Align.START)
        self.save_button.set_child(Adw.ButtonContent(icon_name="list-add-symbolic", label=tr("Сохранить")))
        self.save_button.set_tooltip_text(tr("Сохранить показанные значения как новый пресет (Ctrl+S)"))
        self.save_button.connect("clicked", lambda *_: self.new())
        self.append(self.save_button)
        self.buttons = {}
        self.items = []
        self.refresh()

    def ready(self):
        win = self.owner
        return (win.named is self and win.can_edit() and not win.state.simulated
                and not (win.busy or win.closed or win.monitor.active or win.queued_action))

    @staticmethod
    def file_stamp():
        try:
            info = client.snapshot_path("presets").lstat()
            return info.st_ino, info.st_mtime_ns, info.st_ctime_ns
        except OSError as exc:
            return exc.errno

    def sync_file(self):
        # A terminal command can add a preset while the editor holds a draft.
        if not self.owner.get_visible_dialog() and self.stamp != self.file_stamp():
            self.refresh()
            self.owner.build_menu()

    def refresh(self):
        state = self.owner.state
        self.stamp = self.file_stamp()
        self.buttons.clear()
        self.items = []
        try:
            self.items = presets.available(state)
            self.empty.set_text(tr("Сохраните настройки для быстрого переключения"))
            self.empty.set_tooltip_text(None)
            self.save_button.set_sensitive(True)
        except (OSError, PowerError) as exc:
            self.empty.set_text(str(exc))
            self.empty.set_tooltip_text(str(exc))
            self.save_button.set_sensitive(False)
        self.empty.set_visible(not self.items)
        self.flow.set_visible(bool(self.items))
        while child := self.flow.get_first_child():
            self.flow.remove(child)
        # A checkmark always describes confirmed hardware values, never a draft.
        matches = [p.name for p in self.items if p.limits == state.values()]
        active = self.owner.last_preset if self.owner.last_preset in matches else next(iter(matches), None)
        for item in self.items:
            control = self.make_button(item, item.name == active)
            self.buttons[item.name] = control
            self.flow.append(control)
            control.get_parent().set_focusable(False)

    def make_button(self, item, active):
        control = Adw.SplitButton(halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
        content = Gtk.Box(spacing=5)
        if active:
            control.add_css_class("preset-active")
            content.append(Gtk.Image(icon_name="object-select-symbolic"))
        content.append(Gtk.Label(label=item.name, max_width_chars=16, ellipsize=Pango.EllipsizeMode.END))
        control.set_child(content)
        action = tr("Активный пресет") if active else tr("Применить сразу")
        control.update_property([Gtk.AccessibleProperty.LABEL], [item.name + " · " + action])
        lines = [item.name + " · " + action]
        for key in ATTRS:
            if key in item.limits:
                abbr = client.label_for(key, self.owner.state.vendor)[1]
                lines.append(f"{abbr}   {item.limits[key]} {unit(key)}")
        control.set_tooltip_text("\n".join(lines))
        control.connect("clicked", lambda *_: self.choose(item))
        menu = Gtk.Popover()
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        actions.add_css_class("power-menu")
        menu.set_child(actions)
        control.set_popover(menu)

        def entry(text, callback, destructive=False):
            def activate(*_):
                menu.popdown()
                if self.ready():
                    callback()
            button = Gtk.Button(label=text)
            button.get_child().set_xalign(0)
            button.add_css_class("flat")
            if destructive:
                button.add_css_class("error")
            button.connect("clicked", activate)
            actions.append(button)

        entry(tr("Открыть в редакторе"), lambda: self.choose(item, preview=True))
        entry(tr("Обновить из редактора…"), lambda: self.confirm(item, delete=False))
        entry(tr("Переименовать…"), lambda: self.name_dialog(item))
        actions.append(Gtk.Separator())
        entry(tr("Удалить…"), lambda: self.confirm(item, delete=True), True)
        return control

    def dialog(self, title, body, accept, callback, *, destructive=False):
        dlg = Adw.AlertDialog(heading=title, body=body, heading_use_markup=False, body_use_markup=False)
        dlg.add_response("cancel", tr("Отмена"))
        dlg.add_response("accept", accept)
        dlg.set_close_response("cancel")
        dlg.set_default_response("cancel" if destructive else "accept")
        dlg.set_response_appearance("accept", Adw.ResponseAppearance.DESTRUCTIVE if destructive
                                    else Adw.ResponseAppearance.SUGGESTED)

        def respond(_, answer):
            if answer == "cancel" or not self.ready():
                return
            try:
                callback(answer)
            except (OSError, PowerError) as exc:
                self.refresh()
                self.owner.message(str(exc), True)
        dlg.connect("response", respond)
        return dlg

    def new(self, after=None):
        if self.ready() and self.save_button.get_sensitive():
            self.name_dialog(after=after)

    def name_dialog(self, item=None, after=None):
        win = self.owner
        field = Gtk.Entry(max_length=presets.MAX_NAME, activates_default=True,
                          placeholder_text=tr("Например, Работа"))
        field.update_property([Gtk.AccessibleProperty.LABEL], [tr("Название пресета")])
        error = Gtk.Label(xalign=0, wrap=True, visible=False)
        error.add_css_class("error")
        error.add_css_class("caption")

        def store(_):
            name = field.get_text()
            if item is None:
                result = presets.save(win.state, name, win.changes)
            else:
                result = presets.rename(item, name)
            if item is None or win.last_preset == item.name:
                win.last_preset = result.name
            self.refresh()
            win.toast(tr("Пресет «{0}» сохранён.").format(result.name))
            if after:
                after()

        if item is None:
            title = tr("Сохранить пресет")
            body = tr("Сохранятся значения из редактора. Лимиты ноутбука и режим вентиляторов не изменятся.")
        else:
            title = tr("Переименовать пресет")
            body = ""
        dlg = self.dialog(title, body, tr("Сохранить"), store)
        extra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        extra.append(field)
        extra.append(error)
        dlg.set_extra_child(extra)
        dlg.set_focus(field)

        def check(*_):
            try:
                name = presets.clean_name(field.get_text())
                if any(p != item and p.name.casefold() == name.casefold() for p in self.items):
                    raise PowerError(tr("Такой пресет уже есть. Выберите другое название."))
            except PowerError as exc:
                error.set_text(str(exc))
                error.set_visible(bool(field.get_text()))
                dlg.set_response_enabled("accept", False)
            else:
                error.set_visible(False)
                dlg.set_response_enabled("accept", item is None or name != item.name)
        field.connect("changed", check)
        if item:
            field.set_text(item.name)
            field.select_region(0, -1)
        check()
        dlg.present(win)

    def confirm(self, item, *, delete):
        win = self.owner

        def store(_):
            if delete:
                presets.delete(item)
                if win.last_preset == item.name:
                    win.last_preset = None
                win.toast(tr("Пресет удалён"))
            else:
                presets.save(win.state, item.name, win.changes, previous=item)
                win.last_preset = item.name
                win.toast(tr("Пресет обновлён"))
            self.refresh()

        if delete:
            title = tr("Удалить пресет «{0}»?").format(item.name)
            body = tr("Настройки ноутбука останутся прежними.")
            action = tr("Удалить")
        else:
            title = tr("Обновить пресет «{0}»?").format(item.name)
            body = tr("Значения из редактора заменят сохранённые. На ноутбуке ничего не изменится.")
            action = tr("Обновить")
        self.dialog(title, body, action, store, destructive=True).present(win)

    def choose(self, item, *, preview=False, confirmed=False):
        win = self.owner
        if not self.ready():
            return
        try:
            items = presets.available(win.state)
            if item not in items:
                raise PowerError(tr("Пресет изменился. Обновите список."))
            plan = item.plan(win.state)
        except (OSError, PowerError) as exc:
            self.refresh()
            win.message(str(exc), True)
            return
        pending = win.state.values() | win.changes
        if (not confirmed and win.changes and pending != item.limits
                and not any(p.limits == pending for p in items)):
            def proceed():
                self.choose(item, preview=preview, confirmed=True)

            def respond(answer):
                if answer == "discard":
                    proceed()
                else:
                    self.new(after=proceed)
            body = tr("В редакторе есть несохранённые изменения. Вы выбрали «{0}».").format(item.name)
            dlg = self.dialog(tr("Сохранить изменения?"), body, tr("Сохранить…"), respond)
            dlg.add_response("discard", tr("Без сохранения"))
            dlg.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
            dlg.present(win)
            return
        if preview:
            win.show_preview(plan)
            win.toast(tr("Проверьте значения и нажмите «Применить»") if plan else tr("Значения уже установлены."))
            return
        win.last_preset = item.name
        if not plan:
            win.discard()
            self.refresh()
            win.toast(tr("Значения уже установлены."))
            return
        # Keep the draft intact until the helper confirms success. No preset
        # name or file path is part of the privileged request.
        win.write("limits", plan, quick=True)
