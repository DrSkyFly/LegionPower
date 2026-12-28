"""GTK monitor. Sampling has a separate lifetime from the power editor."""
from __future__ import annotations

from collections import deque
import math
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk, Pango

from . import monitor
from .i18n import tr
from .core import MODES
from .demo import Demo
from .monitor import format_value as number, memory

STYLE = b"""
.monitor-main { padding: 8px 22px 18px; }
.monitor-card { padding: 13px 15px; }
.monitor-label { font-size: .93em; }
.monitor-main .dim-label { opacity: .76; }
.monitor-title { font-size: 1.08em; font-weight: 700; }
.monitor-value { font-weight: 650; font-feature-settings: "tnum"; }
.monitor-number { font-size: 1.63em; font-weight: 740; font-feature-settings: "tnum"; }
.monitor-ccd { font-size: .88em; }
.monitor-plot { font-size: .85em; }
.monitor-cpu { color: #2364cf; }
.monitor-gpu { color: #087c68; }
.monitor-dark .monitor-cpu { color: #79b4ff; }
.monitor-dark .monitor-gpu { color: #53d9be; }
.monitor-bar trough, .monitor-bar progress { min-height: 5px; border-radius: 6px; }
.monitor-bar trough { background: alpha(currentColor,.09); }
.monitor-cpu progress { background: #3478e5; }
.monitor-gpu progress { background: #119d88; }
.monitor-dark .monitor-cpu progress { background: #79b4ff; }
.monitor-dark .monitor-gpu progress { background: #53d9be; }
.monitor-card separator { margin: 3px 0; }
.monitor-live { color: var(--success-color); }
.monitor-tabs { margin: 0 0 2px; }
.monitor-keys button { padding: 4px 5px; min-height: 24px; }
.monitor-led { font-size: .82em; }
.monitor-warning { color: var(--warning-color); }
"""

# GTK 4.14+ GSK paths keep the plots independent of Python Cairo bindings.
SERIES = (
    ("temp_c", "Температура", "°C", 100, 1),
    ("power_w", "Мощность", "Вт", 100, 1),
    ("usage_pct", "Загрузка", "%", 100, 0),
    ("fan_rpm", "Обороты", "об/мин", 4000, 0),
    ("clock_mhz", "Частота", "МГц", 5000, 0),
)
WINDOW = 60.0


def row(spacing=8, **kwargs):
    return Gtk.Box(spacing=spacing, **kwargs)


def column(spacing=5, **kwargs):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **kwargs)


def text(title="", *classes, **kwargs):
    widget = Gtk.Label(label=title, xalign=0, **kwargs)
    for name in classes:
        widget.add_css_class(name)
    return widget


def card(**kwargs):
    widget = column(**kwargs)
    widget.add_css_class("power-panel")
    widget.add_css_class("monitor-card")
    return widget


def pair(parent, title, source=""):
    line = row(6)
    label = text(title, "monitor-label", "dim-label", hexpand=True)
    label.set_ellipsize(Pango.EllipsizeMode.END)
    line.append(label)
    result = text("", "monitor-value", "monitor-label")
    line.append(result)
    if source:
        line.set_tooltip_text(source)
    parent.append(line)
    return result


def show_reading(label, value):
    """Hide the whole row (or figure with its caption) for a missing reading."""
    label.set_text(value)
    label.get_parent().set_visible(bool(value))


def point(x, y):
    return Graphene.Point().init(x, y)


def rgba(color, alpha=1):
    c = Gdk.RGBA()
    c.parse(color)
    c.alpha = alpha
    return c


def segments(history, field, key):
    """Split at missing data or sampling gaps instead of connecting stale points."""
    lines = []
    last = None
    for stamp, data in history:
        value = getattr(getattr(data, key), field)
        if value is None:
            last = None
            continue
        if last is None or stamp - last > 2.5:
            lines.append([])
        lines[-1].append((stamp, value))
        last = stamp
    return lines


class Plot(Gtk.Widget):
    def __init__(self):
        super().__init__(hexpand=True, height_request=126)
        self.add_css_class("monitor-plot")
        self.paths = []
        self.end = 0
        self.span = 12
        self.top = 100
        self.unit = ""
        self.base = 0
        self.cursor = None
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.hover)
        motion.connect("leave", self.leave)
        self.add_controller(motion)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self.tooltip)

    def update(self, history, mode):
        key, title, self.unit, minimum, self.digits = SERIES[mode]
        self.end = history[-1][0] if history else 0
        elapsed = self.end - history[0][0] if history else 0
        self.span = next((n for n in (12, 20, 40) if elapsed <= n), WINDOW)
        self.paths = [segments(history, key, chip)
                      if history and getattr(getattr(history[-1][1], chip), key) is not None else []
                      for chip in ("cpu", "gpu")]
        values = [v for series in self.paths for line in series for _, v in line]
        self.top = minimum
        self.base = 0
        if values:
            step = 1000 if key in ("fan_rpm", "clock_mhz") else 20
            self.top = max(minimum, math.ceil(max(values) / step) * step)
            if key == "temp_c":
                self.base = min(40, math.floor((min(values) - 4) / 10) * 10)
        self.update_property([Gtk.AccessibleProperty.LABEL], [tr(title) + tr(", история за минуту")])
        self.queue_draw()

    def hover(self, controller, x, y):
        self.cursor = x
        self.queue_draw()

    def leave(self, *_):
        self.cursor = None
        self.queue_draw()

    def tooltip(self, widget, x, y, keyboard, tooltip):
        if not self.paths or keyboard:
            return False
        start, end = self.bounds()
        stamp = self.end - self.span * (end - x) / (end - start)
        if not self.end - self.span <= stamp <= self.end:
            return False
        labels = []
        for name, series in zip(("CPU", "GPU"), self.paths):
            value = min((pair for line in series for pair in line),
                        key=lambda pair: abs(pair[0] - stamp), default=None)
            if value and abs(value[0] - stamp) < 1:
                labels.append(f"{name}   {number(value[1], self.unit, self.digits)}")
        if not labels:
            return False
        tooltip.set_text("\n".join(labels))
        return True

    def bounds(self):
        return 48, max(49, self.get_width() - 10)

    def do_snapshot(self, snapshot):
        dark = Adw.StyleManager.get_default().get_dark()
        colors = ("#79b4ff", "#53d9be") if dark else ("#2364cf", "#087c68")
        ink = "#ffffff" if dark else "#161a22"
        left, right = self.bounds()
        height = self.get_height() - 30
        def put(value, x, y, align=.5):
            layout = self.create_pango_layout(value)
            w, h = layout.get_pixel_size()
            snapshot.save()
            snapshot.translate(point(round(x - w*align), round(y - h/2)))
            snapshot.append_layout(layout, rgba(ink, .66))
            snapshot.restore()

        def grid(x, y, w, h, opacity):
            snapshot.append_color(rgba(ink, opacity), Graphene.Rect().init(x, y, w, h))

        def position(stamp, value):
            return (right - (self.end - stamp) / self.span * (right - left),
                    9 + height * (self.top - value) / (self.top - self.base))

        for i in range(3):
            y = round(9 + i * height / 2)
            put(f"{self.top - i*(self.top-self.base)/2:g}", left-9, y, 1)
            grid(left, y, right-left, 1, .10)
        for i in range(5):
            x = round(left + i * (right-left) / 4)
            tick = f"−{int((4-i)*self.span//4)}" + (tr(" с") if i == 0 else "")
            put(tick if i < 4 else tr("Сейчас"), x, height+23,
                (0 if i == 0 else 1 if i == 4 else .5))
            grid(x, 9, 1, height, .055)
        if not any(self.paths):
            put(tr("Нет показаний"), (left + right) / 2, height * .32)
            return
        stroke = Gsk.Stroke.new(2.2)
        stroke.set_line_join(Gsk.LineJoin.ROUND)
        stroke.set_line_cap(Gsk.LineCap.ROUND)
        for series, color in zip(self.paths, colors):
            for line in series:
                coords = [position(t, v) for t, v in line]
                path = Gsk.PathBuilder.new()
                path.move_to(*coords[0])
                for coord in coords[1:]:
                    path.line_to(*coord)
                if len(coords) > 1:
                    contour = path.to_path()
                    fill = Gsk.PathBuilder.new()
                    fill.move_to(*coords[0])
                    for coord in coords[1:]:
                        fill.line_to(*coord)
                    fill.line_to(coords[-1][0], 9+height)
                    fill.line_to(coords[0][0], 9+height)
                    fill.close()
                    snapshot.append_fill(fill.to_path(), Gsk.FillRule.WINDING, rgba(color, .065))
                    snapshot.append_stroke(contour, stroke, rgba(color))
                if len(coords) == 1 or line[-1][0] == self.end:
                    dot = Gsk.PathBuilder.new()
                    dot.add_circle(point(*coords[-1]), 3.5)
                    snapshot.append_fill(dot.to_path(), Gsk.FillRule.WINDING, rgba(color))
        if self.cursor is not None and left < self.cursor < right:
            grid(round(self.cursor), 9, 1, height, .38)


class ChipPanel:
    def __init__(self, cpu):
        self.cpu = cpu
        self.style = "monitor-cpu" if cpu else "monitor-gpu"
        self.box = box = card(spacing=6)
        top = row(9)
        self.title = text("CPU" if cpu else "GPU", self.style, "monitor-title")
        top.append(self.title)
        self.name = text("", "dim-label", "monitor-label", hexpand=True)
        self.name.set_ellipsize(Pango.EllipsizeMode.END)
        top.append(self.name)
        box.append(top)
        self.figures = row(8)
        self.big = []
        self.ccd_values = {}
        for label in (tr("Температура"), tr("Потребление")):
            item = column(0, hexpand=True)
            value = text("", "monitor-number")
            self.big.append(value)
            item.append(value)
            item.append(text(label, "dim-label", "caption"))
            self.figures.append(item)
            if cpu and len(self.big) == 1:
                self.ccd_box = column(3, valign=Gtk.Align.CENTER, hexpand=True)
                self.ccd_box.add_css_class("monitor-ccd")
                for name in ("CCD1", "CCD2"):
                    line = row(5)
                    line.append(text(name, "dim-label"))
                    self.ccd_values[name] = text("", "monitor-value")
                    line.append(self.ccd_values[name])
                    self.ccd_box.append(line)
                self.figures.append(self.ccd_box)
        box.append(self.figures)
        self.separator = Gtk.Separator()
        box.append(self.separator)
        self.usage = pair(box, tr("Загрузка"), tr("Общая загрузка процессора по /proc/stat") if cpu
                          else tr("Загрузка графического процессора по данным драйвера"))
        self.bar = Gtk.ProgressBar()
        self.bar.add_css_class("monitor-bar")
        self.bar.add_css_class(self.style)
        box.append(self.bar)
        self.clock = pair(box, tr("Частота · средняя") if cpu else tr("Частота ядра"))
        self.other = pair(box, tr("Частота · максимум") if cpu else tr("Частота памяти"))
        self.fan = pair(box, tr("Вентилятор"))
        self.more = pair(box, tr("Оперативная память") if cpu else tr("Видеопамять"))
        self.info = text("", "dim-label", "caption", wrap=True)
        box.append(self.info)

    def update(self, sample, model, ccds=None):
        chip = sample.cpu if self.cpu else sample.gpu
        self.name.set_text(model or (tr("Процессор") if self.cpu else sample.gpu_name or tr("Видеокарта")))
        self.name.set_tooltip_text(self.name.get_text())
        show_reading(self.big[0], number(chip.temp_c, "°C", 1))
        self.big[0].set_tooltip_text(chip.temp_source)
        show_reading(self.big[1], number(chip.power_w, tr("Вт"), 1))
        figures = chip.temp_c is not None or chip.power_w is not None
        if self.cpu:
            for name, value in self.ccd_values.items():
                sensor = (ccds or {}).get(name)
                show_reading(value, number(sensor.value, "°C", 1) if sensor else "")
                value.get_parent().set_tooltip_text(tr(sensor.source) if sensor else None)
            self.ccd_box.set_visible(bool(ccds))
            figures = figures or bool(ccds)
        self.figures.set_visible(figures)
        detail = chip.power_source
        if chip.power_source.startswith("RAPL"):
            detail += tr("\nСредняя мощность процессора между двумя измерениями энергии.")
        if chip.power_limit_w is not None:
            detail += tr("\nДействующий лимит GPU — ") + number(chip.power_limit_w, tr("Вт"), 1)
        self.big[1].set_tooltip_text(detail.strip())
        show_reading(self.usage, number(chip.usage_pct, "%"))
        self.bar.set_fraction((chip.usage_pct or 0) / 100)
        self.bar.set_visible(chip.usage_pct is not None)
        show_reading(self.clock, number(chip.clock_mhz, tr("МГц")))
        self.clock.get_parent().set_tooltip_text(
            " · ".join(filter(None, (tr("Среднее по доступным политикам CPUFreq") if self.cpu else "",
                                     chip.clock_source))))
        show_reading(self.other, number(chip.clock_peak_mhz if self.cpu else chip.memory_mhz, tr("МГц")))
        if self.cpu:
            self.other.get_parent().set_tooltip_text(tr("Максимум среди частот CPU в этом измерении"))
        show_reading(self.fan, number(chip.fan_rpm, tr("об/мин")))
        self.fan.get_parent().set_tooltip_text(chip.fan_source)
        show_reading(self.more, memory(sample.used_mib, sample.total_mib) if self.cpu else
                     memory(chip.used_mib, chip.total_mib))
        note = ""
        if self.cpu and chip.power_w is not None and chip.power_source.startswith("RAPL"):
            note = tr("Мощность по счётчику энергии CPU")
        if not self.cpu and chip.power_limit_w is not None:
            note = tr("Действующий лимит GPU  ·  ") + number(chip.power_limit_w, tr("Вт"), 1)
        self.info.set_text(note)
        self.info.set_visible(bool(note))
        details = any(label.get_text() for label in (self.usage, self.clock, self.other, self.fan, self.info))
        if self.cpu:
            self.title.set_text("CPU" if figures or details else tr("Память"))
            self.name.set_visible(figures or details)
        details = details or bool(self.more.get_text())
        self.separator.set_visible(figures and details)
        self.box.set_visible(figures or details)


class Dashboard(Gtk.ScrolledWindow):
    def __init__(self, hardware, background):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.hw, self.background = hardware, background
        self.sampler = None
        self.names = ("", "")
        self.timer = None
        self.pending = False
        # active tracks the selected tab. The timer belongs to the window
        # after the first visit, so CPU counters survive a trip to Power.
        self.active = False
        self.generation = 0
        self.history = deque(maxlen=65)
        self.mode = self.preferred_mode = 0
        self.last_sample = None
        self.simulated = isinstance(hardware, Demo)
        self.report_only = self.simulated and not hardware.examples
        self.seeded = False
        self.theme_handler = None
        self.connect("map", self._visibility)
        self.connect("unmap", self._visibility)
        self.build_view()

    def retranslate(self):
        paused, expanded = self.pause.get_active(), self.extra.get_expanded()
        self.build_view()
        self._theme()
        if self.last_sample:
            self.display(*self.last_sample)
        self.extra.set_expanded(expanded)
        self.pause.set_active(paused)

    def build_view(self):
        self.sensor_keys = ()
        self.sensor_values = []
        clamp = Adw.Clamp(maximum_size=940, tightening_threshold=860)
        self.set_child(clamp)
        body = column(11)
        body.add_css_class("monitor-main")
        clamp.set_child(body)
        self.body = body
        top = row(8)
        self.live = text("●", "monitor-live", "monitor-led")
        top.append(self.live)
        self.status = text(tr("Чтение датчиков…"), "monitor-label", hexpand=True)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        top.append(self.status)
        self.pause = Gtk.ToggleButton(icon_name="media-playback-pause-symbolic",
                                      tooltip_text=tr("Приостановить измерения"))
        self.pause.add_css_class("flat")
        self.pause.connect("toggled", self.toggle_pause)
        top.append(self.pause)
        self.clear = Gtk.Button(icon_name="edit-clear-all-symbolic", tooltip_text=tr("Очистить графики"))
        self.clear.add_css_class("flat")
        self.clear.connect("clicked", lambda *_: self.clear_history())
        top.append(self.clear)
        body.append(top)
        self.note = text("", "dim-label", "monitor-label", wrap=True)
        self.note.set_visible(False)
        body.append(self.note)

        self.panes = row(12, homogeneous=True)
        self.cpu, self.gpu = ChipPanel(True), ChipPanel(False)
        self.panes.append(self.cpu.box)
        self.panes.append(self.gpu.box)
        body.append(self.panes)

        self.graph = card(spacing=8)
        controls = row(4, homogeneous=True)
        controls.add_css_class("monitor-keys")
        self.buttons = []
        for idx, (_, name, *_) in enumerate(SERIES):
            toggle = Gtk.ToggleButton(label=tr(name))
            toggle.add_css_class("flat")
            if self.buttons:
                toggle.set_group(self.buttons[0])
            else:
                toggle.set_active(True)
            toggle.connect("toggled", self.select, idx)
            controls.append(toggle)
            self.buttons.append(toggle)
        self.graph.append(controls)
        self.plot = Plot()
        self.graph.append(self.plot)
        keys = row(8, homogeneous=True)
        self.legend = [text("", "monitor-label", "monitor-value", "monitor-" + k) for k in ("cpu", "gpu")]
        self.legend[1].set_xalign(1)
        for label in self.legend:
            keys.append(label)
        self.graph.append(keys)
        body.append(self.graph)

        self.lower = row(12, homogeneous=True)
        self.battery = card(spacing=6)
        title = row()
        title.append(text(tr("Батарея"), "monitor-title", hexpand=True))
        self.charge = text("", "monitor-value")
        title.append(self.charge)
        self.battery.append(title)
        self.battery_bar = Gtk.ProgressBar()
        self.battery_bar.add_css_class("monitor-bar")
        self.battery_bar.add_css_class("monitor-gpu")
        self.battery.append(self.battery_bar)
        self.bat_status = text("", "dim-label", "monitor-label", wrap=True)
        self.battery.append(self.bat_status)
        self.bat_power = pair(self.battery, tr("Мощность батареи"), tr("Заряд или разряд самой батареи"))
        self.health = pair(self.battery, tr("Остаточная ёмкость"), tr("Полная ёмкость относительно проектной"))
        self.cycles = pair(self.battery, tr("Циклы зарядки"))
        self.lower.append(self.battery)

        self.sensors = card(spacing=6)
        self.sensors.append(text(tr("Другие датчики"), "monitor-title"))
        self.sensor_box = column(5)
        self.sensors.append(self.sensor_box)
        self.lower.append(self.sensors)
        body.append(self.lower)
        self.extra = Gtk.Expander(label=tr("Дополнительные датчики"))
        self.extra_box = card(spacing=6, margin_top=8)
        self.extra.set_child(self.extra_box)
        body.append(self.extra)
        for widget in (self.clear, self.panes, self.graph, self.lower, self.extra):
            widget.set_visible(False)
        if self.report_only:
            self.status.set_text(tr("В отчёте нет показаний датчиков. Для мониторинга откройте приложение без деморежима."))
            self.status.set_wrap(True)
            self.status.set_ellipsize(Pango.EllipsizeMode.NONE)
            for widget in (self.pause, self.live):
                widget.set_visible(False)

    def _theme(self, *_):
        if Adw.StyleManager.get_default().get_dark():
            self.body.add_css_class("monitor-dark")
        else:
            self.body.remove_css_class("monitor-dark")
        self.plot.queue_draw()

    def _visibility(self, *_):
        if self.get_mapped() and self.active:
            if self.theme_handler is None:
                self.theme_handler = Adw.StyleManager.get_default().connect("notify::dark", self._theme)
                self._theme()
                if self.timer is not None and self.last_sample:
                    self.display(*self.last_sample)
            self.start()
        elif self.theme_handler is not None:
            Adw.StyleManager.get_default().disconnect(self.theme_handler)
            self.theme_handler = None

    def activate(self, active, names):
        self.active, self.names = active, names
        self._visibility()

    def start(self):
        if self.timer is not None or self.report_only or self.pause.get_active():
            return
        if not self.simulated:
            self.sampler = monitor.Sampler(self.hw.root)
        self.status.set_text(tr("Чтение датчиков…"))
        self.live.add_css_class("monitor-live")
        self.timer = GLib.timeout_add(1000, self.poll)
        self.poll()

    def stop(self):
        if self.timer is None:
            return
        self.generation += 1
        GLib.source_remove(self.timer)
        self.timer = None
        self.sampler = None

    def toggle_pause(self, toggle):
        if toggle.get_active():
            toggle.set_icon_name("media-playback-start-symbolic")
            toggle.set_tooltip_text(tr("Продолжить измерения"))
            self.stop()
            self.live.remove_css_class("monitor-live")
            self.status.set_text(tr("Пауза  ·  Показаны последние измерения"))
        else:
            toggle.set_icon_name("media-playback-pause-symbolic")
            toggle.set_tooltip_text(tr("Приостановить измерения"))
            self._visibility()

    def poll(self):
        if self.timer is None:
            return False
        window = self.get_root()
        if self.pending or window is None or not window.get_mapped():
            return True
        surface = window.get_surface()
        if isinstance(surface, Gdk.Toplevel) and surface.get_state() & Gdk.ToplevelState.MINIMIZED:
            return True
        if self.simulated:
            now = monitor.elapsed_time()
            state = self.hw.state()
            def sample_at(stamp):
                return monitor.example(stamp, state.mode, chiplets=state.vendor == "AMD")
            if not self.seeded:
                for offset in range(60, 0, -1):
                    self.history.append((now - offset, sample_at(now - offset)))
                self.seeded = True
            self.render(now, sample_at(now))
            return True
        self.pending = True
        generation, sampler = self.generation, self.sampler

        def task():
            if sampler.counters.previous is None:
                sampler.prime()
                time.sleep(.28)
                if self.generation != generation:
                    return None
            return sampler.read()

        def done(sample, problem):
            self.pending = False
            if self.generation != generation:
                return
            self.render(monitor.elapsed_time(), monitor.Sample() if problem else sample, failed=bool(problem))
        self.background(task, done)
        return True

    def select(self, button, idx):
        if button.get_active() and idx != self.mode:
            self.preferred_mode = idx
            self.refresh_plot()

    def clear_history(self):
        self.history.clear()
        self.refresh_plot()

    def refresh_plot(self):
        latest = self.history[-1][1] if self.history else None
        available = []
        for idx, (button, (key, *_)) in enumerate(zip(self.buttons, SERIES)):
            present = latest is not None and any(getattr(chip, key) is not None for chip in (latest.cpu, latest.gpu))
            button.set_visible(present)
            if present:
                available.append(idx)
        self.graph.set_visible(bool(available))
        self.clear.set_visible(bool(available))
        if available:
            # Keep the user's choice across a temporary loss of a sensor.
            self.mode = self.preferred_mode if self.preferred_mode in available else available[0]
            self.buttons[self.mode].set_active(True)
        self.plot.update(self.history, self.mode)
        _, _, unit, _, digits = SERIES[self.mode]
        for name, label, paths in zip(("CPU", "GPU"), self.legend, self.plot.paths):
            label.set_visible(bool(paths))
            if paths:
                peak = max(v for line in paths for _, v in line)
                current = paths[-1][-1][1]
                label.set_text(tr("●  {0}  {1}   ·   пик {2}").format(name, number(current, unit, digits), number(peak, unit, digits)))
            else:
                label.set_text("")
        self.legend[1].set_xalign(1 if self.legend[0].get_visible() else 0)

    def update_sensors(self, readings):
        sensors = sorted(readings, key=lambda s: (s.unit != "об/мин", " · " in s.name, s.display_name()))
        keys = tuple((s.name, s.unit, s.source) for s in sensors)
        if keys != self.sensor_keys:
            self.sensor_keys = keys
            for panel in (self.sensor_box, self.extra_box):
                while child := panel.get_first_child():
                    panel.remove(child)
            self.sensor_values = []
            for idx, sensor in enumerate(sensors):
                box = self.sensor_box if idx < 5 else self.extra_box
                self.sensor_values.append(pair(box, sensor.display_name(), tr(sensor.source)))
        self.extra.set_visible(len(sensors) > 5)
        self.sensors.set_visible(bool(sensors))
        for sensor, label in zip(sensors, self.sensor_values):
            digits = int(sensor.unit == "°C")
            label.set_text(("▲  " if sensor.high else "") + number(sensor.value, sensor.unit, digits))
            info = tr(sensor.source)
            if sensor.high:
                label.add_css_class("monitor-warning")
                info += tr("\nДатчик сообщает о превышении порога")
                if sensor.limit_c is not None:
                    info += f" {sensor.limit_c:g} °C"
            else:
                label.remove_css_class("monitor-warning")
            label.get_parent().set_tooltip_text(info)

    def render(self, now, sample, failed=False):
        self.history.append((now, sample))
        while self.history and now - self.history[0][0] > WINDOW:
            self.history.popleft()
        self.last_sample = (sample, failed, time.strftime("%H:%M:%S"))
        if self.active and self.get_mapped():
            self.display(*self.last_sample)

    def display(self, sample, failed, timestamp):
        if failed:
            self.live.remove_css_class("monitor-live")
        else:
            self.live.add_css_class("monitor-live")
        status = [tr("Демо") if sample.simulated else tr("Обновление раз в секунду"), timestamp]
        if sample.profile in MODES:
            status.append(tr(MODES[sample.profile]))
        if sample.ac is not None:
            status.append(tr("От сети") if sample.ac else tr("От батареи"))
        self.status.set_text("   ·   ".join(status))
        ccds, others = sample.split_sensors()
        self.cpu.update(sample, self.names[0], ccds)
        self.gpu.update(sample, self.names[1])
        self.panes.set_visible(self.cpu.box.get_visible() or self.gpu.box.get_visible())
        self.refresh_plot()
        values = monitor.battery_values(sample.battery)
        self.battery.set_visible(any(values))
        charge, state, power, health, cycles = values
        self.charge.set_text(charge)
        self.charge.set_visible(bool(charge))
        self.battery_bar.set_visible(bool(charge))
        if charge:
            self.battery_bar.set_fraction(sample.battery.percent / 100)
        self.bat_status.set_text(state)
        self.bat_status.set_visible(bool(state))
        show_reading(self.bat_power, power)
        show_reading(self.health, health)
        show_reading(self.cycles, cycles)
        self.update_sensors(others)
        self.lower.set_visible(self.battery.get_visible() or self.sensors.get_visible())
        self.note.set_visible(not self.panes.get_visible() and not self.lower.get_visible())
        self.note.set_text(tr("Не удалось обновить показания. Повтор через секунду.") if failed
                           else tr("Нет доступных показаний."))
