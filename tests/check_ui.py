"""X11 integration test. The only sender provided is a fake WMI controller."""
from pathlib import Path
from dataclasses import replace
from itertools import product
import os
import subprocess
import sys
import time
import tempfile
from unittest.mock import patch

import gi
gi.require_version("GdkX11", "4.0")
from gi.repository import GdkX11
from legion_power import client, demo, i18n, monitor, presets
from legion_power.core import ATTRS, Hardware, execute
from legion_power.dashboard import Dashboard, SERIES
from legion_power.ui import Adw, GLib, Gio, Gtk, Window, load_style
from tests.hardware_fixture import Rig, put

OUT = Path("build/ui")
OUT.mkdir(parents=True, exist_ok=True)
ERRORS = []


def pump(seconds=0.1, condition=lambda: True):
    end = time.monotonic() + 6
    ready = time.monotonic() + seconds
    while time.monotonic() < ready or not condition():
        if ERRORS:
            raise ERRORS[0]
        if time.monotonic() > end:
            raise AssertionError("GTK operation did not complete")
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        time.sleep(0.005)


def wait(win):
    pump(0.27, lambda: not win.busy and not win.reading)


def widgets(parent):
    child = parent.get_first_child()
    while child:
        yield child
        yield from widgets(child)
        child = child.get_next_sibling()


def respond(win, response, text=None):
    pump(.1, lambda: win.get_visible_dialog() is not None)
    dialog = win.get_visible_dialog()
    if text is not None:
        field = dialog.get_extra_child().get_first_child()
        assert isinstance(field, Gtk.Entry)
        field.set_text(text)
    assert dialog.get_response_enabled(response)
    label = dialog.get_response_label(response)
    button, = (w for w in widgets(dialog) if isinstance(w, Gtk.Button) and w.get_label() == label)
    button.emit("clicked")
    pump(.32, lambda: win.get_visible_dialog() != dialog)


def check_named_presets(app):
    rig = Rig()
    put(rig.extra / "fan_full_speed", 0)
    initial = rig.state()
    sent = []

    def send(payload):
        sent.append(payload)
        execute(rig, payload)

    def click(name):
        win.named.buttons[name].emit("clicked")

    def menu(name, index):
        control = win.named.buttons[name]
        options = [w for w in widgets(control.get_popover().get_child()) if isinstance(w, Gtk.Button)]
        options[index].emit("clicked")

    win = Window(app, rig, send)
    win.present()
    wait(win)
    assert not win.named.buttons and not win.named.flow.get_visible()
    win.named.save_button.emit("clicked")
    assert not win.get_visible_dialog().get_response_enabled("accept")
    respond(win, "accept", "Работа")
    assert win.named.buttons["Работа"].has_css_class("preset-active")
    win.rows["spl"].spin.set_value(85)
    win.rows["ctgp"].spin.set_value(95)
    draft = win.changes.copy()
    win.activate_action("win.store", None)
    dialog = win.get_visible_dialog()
    dialog.get_extra_child().get_first_child().set_text("  работа ")
    assert not dialog.get_response_enabled("accept")
    respond(win, "accept", "Игра")
    assert not win.named.buttons["Игра"].has_css_class("preset-active")
    assert win.changes == draft and rig.state() == initial and not sent
    win.discard()
    win.language_action.activate(GLib.Variant("s", "en"))
    assert win.named.save_button.get_child().get_label() == "Save"
    assert list(win.named.buttons) == ["Работа", "Игра"]
    assert "Apply now" in win.named.buttons["Игра"].get_tooltip_text()
    win.fetch(automatic=True)
    click("Игра")
    wait(win)
    assert len(sent) == 1 and sent[0]["data"] == draft
    assert rig.state().values() == initial.values() | draft and not win.changes
    assert win.named.buttons["Игра"].has_css_class("preset-active")
    click("Игра")
    assert len(sent) == 1
    menu("Работа", 0)
    assert win.apply.get_sensitive() and len(sent) == 1
    win.discard()
    win.rows["ctgp"].spin.set_value(90)
    click("Работа")
    respond(win, "cancel")
    assert win.changes == {"ctgp": 90} and len(sent) == 1
    click("Работа")
    respond(win, "accept")
    respond(win, "accept", "Тест")
    wait(win)
    assert rig.state() == initial and not win.changes and len(sent) == 2
    assert presets.find(win.state, "Тест").limits["ctgp"] == 90
    menu("Тест", 2)
    respond(win, "accept", "Тест & <GPU>")
    win.rows["spl"].spin.set_value(55)
    menu("Тест & <GPU>", 1)
    respond(win, "accept")
    assert presets.find(win.state, "Тест & <GPU>").limits == initial.values() | {"spl": 55}
    menu("Тест & <GPU>", 3)
    respond(win, "cancel")
    assert "Тест & <GPU>" in win.named.buttons
    menu("Тест & <GPU>", 3)
    respond(win, "accept")
    assert "Тест & <GPU>" not in win.named.buttons and len(sent) == 2
    win.sender = lambda _: (_ for _ in ()).throw(RuntimeError("Simulated cancellation"))
    click("Игра")
    respond(win, "discard")
    wait(win)
    assert win.changes == {"spl": 55} and rig.state() == initial
    assert win.named.buttons["Работа"].has_css_class("preset-active")
    win.sender = send
    click("Игра")
    respond(win, "discard")
    wait(win)
    assert not win.changes and len(sent) == 3 and win.state.fan_full_speed is False
    win.close()
    pump()
    win = Window(app, rig, send)
    win.set_default_size(638, 730)
    win.present()
    wait(win)
    assert win.named.buttons["Игра"].has_css_class("preset-active") and len(sent) == 3
    # A CLI save updates the buttons on the next poll without discarding edits.
    win.rows["ctgp"].spin.set_value(100)
    external = presets.save(win.state, "CLI", {"ctgp": 105})
    win.fetch(automatic=True)
    wait(win)
    assert "CLI" in win.named.buttons and win.changes == {"ctgp": 100}
    presets.delete(external)
    click("CLI")
    assert "CLI" not in win.named.buttons and len(sent) == 3
    assert win.changes == {"ctgp": 100} and not win.get_visible_dialog()
    win.discard()
    for i in range(8):
        presets.save(win.state, f"{i} " + "Ш" * 36)
    win.fetch(automatic=True)
    wait(win)
    assert win.named.get_height() >= 68
    assert win.scroll.get_hadjustment().get_upper() <= win.scroll.get_hadjustment().get_page_size() + 1
    put(rig.adapter / "online", 0)
    win.fetch(automatic=True)
    wait(win)
    assert not win.named.get_sensitive()
    click("Работа")
    assert len(sent) == 3 and not win.busy
    win.close()
    pump()
    rig.close()
    i18n.select("ru")


def capture(win, name):
    # A periodic read can start during the layout pass. Finish it before
    # changing the test controller so the next refresh sees the new state.
    pump(0.3, lambda: not win.busy and not win.reading)
    if not Adw.StyleManager.get_default().get_dark():
        return
    surface = win.get_surface()
    assert isinstance(surface, GdkX11.X11Surface)
    subprocess.run(["import", "-window", str(surface.get_xid()), str(OUT / (name + ".png"))], check=True)
    print(name, win.get_width(), win.get_height(), "content", win.body.get_height(),
          "scroll", win.scroll.get_height(), "status", win.status.get_label())


def check_history(page):
    """Keep gaps visible and expire old peaks across a long suspend."""
    page.pause.set_active(True)
    page.clear_history()
    page.buttons[0].set_active(True)
    for stamp, value in [(0, 45), (1, 47), (2, None), (3, 47), (4, 49), (11, 56), (12, 57)]:
        sample = monitor.Sample(simulated=True)
        sample.cpu.temp_c = value
        page.render(stamp, sample)
    assert [len(line) for line in page.plot.paths[0]] == [2, 2, 2]
    assert not page.plot.paths[1] and page.plot.span == 12
    for stamp in range(13, 64):
        page.render(stamp, monitor.example(stamp, "custom"))
    assert page.plot.span == 60
    assert [stamp for stamp, _ in page.history] == [3, 4, *range(11, 64)]
    page.render(200, monitor.Sample(simulated=True))
    assert len(page.history) == 1 and page.plot.span == 12 and not any(page.plot.paths)
    assert all("пик" not in label.get_text() for label in page.legend)
    assert page.get_hadjustment().get_upper() <= page.get_hadjustment().get_page_size() + 1


def check_availability():
    """Zero is a reading. Exercise all combinations without mapping the page."""
    page = Dashboard(None, None)

    def show(stamp, sample):
        page.render(stamp, sample)
        page.display(*page.last_sample)

    def chip(mask):
        return monitor.Chip(**{series[0]: 0 for series, bit in zip(SERIES, mask) if bit})

    for stamp, bits in enumerate(product((False, True), repeat=2 * len(SERIES))):
        cpu, gpu = bits[:len(SERIES)], bits[len(SERIES):]
        show(stamp, monitor.Sample(cpu=chip(cpu), gpu=chip(gpu)))
        for panel, mask in ((page.cpu, cpu), (page.gpu, gpu)):
            fields = (*panel.big, panel.usage, panel.fan, panel.clock)
            assert tuple(f.get_parent().get_visible() for f in fields) == mask
            assert panel.box.get_visible() == any(mask)
        assert page.graph.get_visible() == page.clear.get_visible() == page.panes.get_visible() == any(bits)
        assert [b.get_visible() for b in page.buttons] == [a or b for a, b in zip(cpu, gpu)]
        if any(bits):
            assert page.buttons[page.mode].get_visible() and page.buttons[page.mode].get_active()
        assert [w.get_visible() for w in page.legend] == [cpu[page.mode], gpu[page.mode]]
    page.clear_history()
    for stamp, bits in enumerate(product((False, True), repeat=5)):
        charge, state, power, health, cycles = bits
        battery = monitor.Battery("Full" if state else "Unknown", 0 if charge else None,
                                  0 if power else None, 0 if health else None, 0 if cycles else None)
        show(stamp, monitor.Sample(battery=battery))
        assert page.lower.get_visible() == page.battery.get_visible() == any(bits)
        assert page.charge.get_visible() == page.battery_bar.get_visible() == charge
        assert page.bat_status.get_visible() == state
        assert [w.get_parent().get_visible() for w in (page.bat_power, page.health, page.cycles)] == list(bits[2:])


def check_sparse(win):
    """Use changing subsets on one page so stale widgets and graphs are caught."""
    page = win.monitor
    assert page.pause.get_active()

    def buttons():
        return [i for i, button in enumerate(page.buttons) if button.get_visible()]

    empty = monitor.Sample(simulated=True, gpu_status="Видеокарта спит", gpu_name="RTX",
                           battery=monitor.Battery("Unknown", None, None, None, None))
    page.render(300, empty)
    assert not any(w.get_visible() for w in (page.panes, page.lower, page.extra, page.graph, page.clear))
    assert not buttons() and page.note.get_visible()
    cpu_only = replace(empty, cpu=monitor.Chip(clock_mhz=2345, usage_pct=0),
                       battery=monitor.Battery("Unknown", None, 0, None, 0))
    page.render(301, cpu_only)
    assert page.cpu.box.get_visible() and not page.gpu.box.get_visible()
    assert page.cpu.bar.get_visible() and page.cpu.usage.get_text() == "0 %"
    assert not page.cpu.figures.get_visible() and not page.cpu.separator.get_visible()
    assert not any(w.get_parent().get_visible() for w in (page.cpu.fan, page.cpu.more, page.cpu.other, page.health))
    assert page.battery.get_visible() and page.cycles.get_text() == "0"
    assert page.bat_power.get_text() == "0,0 Вт" and not page.bat_status.get_visible()
    assert not page.battery_bar.get_visible() and not page.charge.get_visible()
    assert not page.sensors.get_visible() and not page.note.get_visible()
    assert buttons() == [2, 4] and page.mode == 2 and page.buttons[2].get_active()
    assert page.legend[0].get_visible() and not page.legend[1].get_visible()
    page.buttons[4].set_active(True)
    assert page.mode == 4
    both = replace(cpu_only, gpu=monitor.Chip(fan_rpm=0, clock_mhz=1750))
    page.render(302, both)
    assert buttons() == [2, 3, 4] and all(page.plot.paths)
    assert page.gpu.fan.get_text() == "0 об/мин" and page.gpu.fan.get_parent().get_visible()
    assert not page.gpu.bar.get_visible() and not page.gpu.info.get_visible()
    assert all(w.get_visible() for w in page.legend)
    page.render(303, cpu_only)
    assert not page.gpu.box.get_visible() and not page.legend[1].get_visible() and not page.plot.paths[1]
    assert buttons() == [2, 4] and page.mode == 4
    page.render(304, replace(empty, gpu=monitor.Chip(power_w=0)))
    assert buttons() == [1] and page.mode == 1 and page.buttons[1].get_active()
    assert page.gpu.big[1].get_parent().get_visible() and not page.gpu.big[0].get_parent().get_visible()
    assert not page.gpu.separator.get_visible() and not page.cpu.box.get_visible()
    assert not page.legend[0].get_visible() and page.legend[1].get_visible()
    page.render(305, both)
    assert page.mode == 4 and len(page.plot.paths[1]) == 2
    page.render(306, replace(empty, sensors=[monitor.Sensor("SSD", 45, "°C", "nvme")]))
    assert page.lower.get_visible() and page.sensors.get_visible() and not page.battery.get_visible()
    assert not page.panes.get_visible() and not page.graph.get_visible()
    assert not any(page.plot.paths) and not any(w.get_visible() for w in page.legend)

    for mask in (3, 1, 2, 0, 3):
        readings = [monitor.Sensor(f"CPU · CCD{n}", n + 38.5, "°C", "k10temp")
                    for n in (1, 2) if mask & n]
        page.render(307, replace(empty, sensors=readings))
        assert page.cpu.ccd_box.get_visible() == bool(mask)
        assert page.cpu.box.get_visible() == bool(mask)
        assert not page.sensors.get_visible() and not page.extra.get_visible()
        assert not page.cpu.big[0].get_parent().get_visible()
        assert not page.graph.get_visible()
        for n in (1, 2):
            value = page.cpu.ccd_values[f"CCD{n}"]
            assert value.get_parent().get_visible() == bool(mask & n)
            assert bool(value.get_text()) == bool(mask & n)

    page.clear_history()
    for stamp in range(310, 371):
        data = monitor.example(stamp, "balanced")
        page.render(stamp, replace(data, ac=False, gpu=monitor.Chip(), cpu=replace(data.cpu, power_w=None, fan_rpm=None),
                                   battery=monitor.Battery("Discharging", 73, 16, None, None),
                                   sensors=data.sensors[2:4]))
    page.buttons[0].set_active(True)
    assert buttons() == [0, 2, 4] and page.mode == 0
    assert page.cpu.separator.get_visible() and not page.cpu.big[1].get_parent().get_visible()
    assert not page.cycles.get_parent().get_visible() and page.battery_bar.get_visible()
    capture(win, "monitor-sparse")
    assert page.get_hadjustment().get_upper() <= page.get_hadjustment().get_page_size() + 1


def check_universal_controls(app):
    rig = Rig(extra=False, vendor="GenuineIntel")
    rig.release = "6.18.71-2-lts"
    rig.native.parent.rename(rig.root / "parked")
    put(rig.dmi / "product_name", "TEST")
    put(rig.dmi / "product_version", "Legion Pro 7 16IAX10H")
    put(rig.dmi / "bios_version", "TEST01WW")
    put(rig.extra / "abi_version", 1)
    put(rig.root / "module/legion_power_extra/version", "0.5.0")
    for key, data in demo._CONTROLS.items():
        path = rig.limit(key, rig.extra, data)
        put(path / "write_ready", 0 if key in ("boost", "cpu_temp") else 1)
        put(path / "profile_balanced", data[0])
    win = Window(app, rig, lambda request: execute(rig, request))
    win.set_default_size(638, 730)
    win.present()
    wait(win)
    assert set(win.rows) == set(ATTRS) and len(win.rows) == 18
    assert not win.fan_button.get_visible() and win.copy_button.get_sensitive()
    assert not hasattr(win.rows["boost"], "spin") and not hasattr(win.rows["cpu_temp"], "spin")
    assert win.rows["ctgp"].spin.get_adjustment().get_step_increment() == 5
    assert win.scroll.get_hadjustment().get_upper() <= win.scroll.get_hadjustment().get_page_size() + 1
    assert win.scroll.get_vadjustment().get_upper() > win.scroll.get_vadjustment().get_page_size()
    win.rows["ctgp"].spin.set_value(85)
    assert win.changes == {"ctgp": 85} and not rig.writes
    win.apply.emit("clicked")
    wait(win)
    assert rig.writes == [("gpu_nv_ctgp", "85")] and rig.state().values()["ctgp"] == 85
    win.close()
    pump()
    rig.close()


def check_demo(app):
    with patch("legion_power.ui.physical_names", side_effect=AssertionError("real devices")), \
            patch.object(client, "snapshot_path", side_effect=AssertionError("real presets")), \
            patch.object(client, "preserve", side_effect=AssertionError("saved a demo")):
        for key in ("intel-10", "amd-10", "intel-9", "amd-9", "intel-8", "amd-8"):
            initial = demo.sample(key)
            device = demo.Demo(initial, examples=True)
            win = Window(app, device, device.send)
            win.present()
            wait(win)
            assert "Демо" in win.header.get_title()
            assert initial.vendor in win.header.get_subtitle()
            assert f"Gen {initial.generation}" in win.header.get_subtitle()
            assert list(win.rows) == list(initial.limits)
            assert not win.menu.get_visible()
            win.save_custom()
            name = win.rows["spl"].get_first_child().get_last_child().get_text()
            assert name.startswith("PL1" if initial.vendor == "Intel" else "SPL")
            if key == "intel-10":
                assert "fppt" not in win.rows and len(win.cards) == 3
                assert win.rows["tau"].get_last_child().get_text() == "с"
                assert win.rows["cpu_temp"].get_last_child().get_text() == "°C"
                assert win.rows["gpu_temp"].get_last_child().get_text() == "°C"
                capture(win, "intel-10")
                assert "PL1 ≤ PL2" in win.rows["spl"].spin.get_tooltip_text()
                win.rows["spl"].spin.set_value(170)
                assert win.changes == {"spl": 170, "sppt": 170}
                win.rows["sppt"].scale.set_value(100)
                assert win.changes == {"sppt": 100} and win.rows["spl"].spin.get_value() == 100
                assert not win.rows["spl"].has_css_class("changed")
                win.discard()
                win.rows["tau"].spin.set_value(40)
                assert "56 → 40 с" in win.status.get_label()
                win.apply.emit("clicked")
                wait(win)
                assert device.state().values()["tau"] == 40
                assert demo.sample(key).values()["tau"] == 56
                win.rows["cpu_temp"].spin.set_value(94)
                assert "95 → 94 °C" in win.status.get_label()
                win.modes["balanced"].emit("clicked")
                wait(win)
                assert not win.rows and win.state.mode == "balanced"
                assert not win.apply.get_visible() and not win.reset.get_visible()
                assert win.metrics["spl"].get_text() == "70 Вт"
                assert win.metrics["cpu_temp"].get_text() == "100 °C"
                win.modes["custom"].emit("clicked")
                wait(win)
                assert win.changes == {"cpu_temp": 94} and win.state.values()["cpu_temp"] == 95
                assert win.apply.get_visible() and win.apply.get_sensitive()
                win.apply.emit("clicked")
                wait(win)
                assert device.state().values()["cpu_temp"] == 94 and not win.changes
            if key == "amd-8":
                win.set_default_size(820, 940)
                capture(win, "amd-8")
                win.set_default_size(820, 900)
                with patch.object(monitor, "Sampler", side_effect=AssertionError("real sampler")):
                    win.show_page("monitor")
                    pump(.35)
                    assert win.monitor.active and win.monitor.history[-1][1].simulated
                    assert not win.bottom.get_visible()
                    assert "Демо" in win.monitor.status.get_text()
                    assert len(win.monitor.history) >= 55
                    capture(win, "monitor")
                    for index, option in enumerate(win.monitor.buttons):
                        option.set_active(True)
                        pump(.08)
                        assert win.monitor.mode == index
                        assert win.monitor.plot.paths[0] and win.monitor.plot.paths[1]
                    win.monitor.buttons[1].set_active(True)
                    win.set_default_size(638, 730)
                    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
                    capture(win, "monitor-dark")
                    assert win.monitor.body.has_css_class("monitor-dark")
                    check_history(win.monitor)
                    check_sparse(win)
                    history = tuple(win.monitor.history)
                    win.language_action.activate(GLib.Variant("s", "en"))
                    assert win.monitor.pause.get_active() and tuple(win.monitor.history) == history
                    assert win.monitor.buttons[0].get_label() == "Temperature"
                    assert "Paused" in win.monitor.status.get_text()
                    assert win.monitor.timer is None and not win.monitor.gpu.box.get_visible()
                    assert "MHz" in win.monitor.cpu.clock.get_text()
                    assert win.language_button.get_label() == "EN"
                    win.language_action.activate(GLib.Variant("s", "ru"))
                    assert i18n.language == "ru" and "Пауза" in win.monitor.status.get_text()
                    win.set_default_size(820, 900)
                    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
                    win.monitor.extra.set_expanded(True)
                    win.show_page("power")
                    wait(win)
                    assert not win.monitor.active and win.monitor.timer is None
                win.modes["performance"].emit("clicked")
                wait(win)
                assert win.metrics["ctgp"].get_text() == "115 Вт"
                assert not win.apply.get_visible()
                capture(win, "performance")
            if key == "amd-10":
                assert "spl_cl" in win.rows and len(win.cards) == 4
                win.set_default_size(638, 730)
                capture(win, "amd-10")
                win.rows["spl_cl"].spin.set_value(60)
                assert win.changes == {"spl_cl": 60, "sppt_cl": 60}
                win.rows["spl_cl"].scale.set_value(85)
                assert win.changes == {"spl_cl": 85, "sppt_cl": 85, "fppt_cl": 85}
                assert win.rows["spl"].spin.get_value() == initial.limits["spl"].value
                assert win.apply.get_sensitive()
            if key in ("amd-9", "intel-9"):
                assert len(win.cards) == (2 if key == "amd-9" else 1)
            win.close()
            pump()
        state = demo.sample("intel-9")
        reduced = replace(state, choices=("balanced", "custom"), profile_writable=False,
                          limits={"spl": replace(state.limits["spl"], step=0), "sppt": state.limits["sppt"]})
        device = demo.Demo(reduced)
        win = Window(app, device, device.send)
        win.present()
        wait(win)
        assert list(win.modes) == ["balanced", "custom"]
        assert not win.modes["balanced"].get_sensitive()
        assert not hasattr(win.rows["spl"], "spin") and "шаг" in win.rows["spl"].get_tooltip_text()
        assert win.rows["sppt"].spin.get_sensitive()
        assert "1 из 2" in win.status.get_label()
        win.close()
        pump()
        with patch.object(monitor, "Sampler", side_effect=AssertionError("hardware from report")):
            replay = demo.Demo(state)
            win = Window(app, replay, replay.send)
            win.present()
            wait(win)
            win.show_page("monitor")
            pump()
            assert win.monitor.report_only and win.monitor.timer is None and not win.monitor.history
            win.close()
            pump()
        device = demo.Demo(replace(state, mode="balanced", choices=("low-power", "balanced"), limits={}))
        win = Window(app, device, device.send)
        win.present()
        wait(win)
        assert list(win.modes) == ["low-power", "balanced"] and not win.rows and not win.cards
        win.close()
        pump()


def check_custom_controls(app):
    rig = Rig()
    put(rig.extra / "fan_full_speed", 0)
    for key, n in {"cpu_temp": (85, 85, 100, 1, 100), "gpu_temp": (75, 75, 87, 1, 87)}.items():
        rig.limit(key, rig.extra, n)
    for mode, attr in (("low-power", "profile_low_power"), ("balanced", "profile_balanced"),
                       ("performance", "profile_performance")):
        for k, n in (demo._PRESETS[mode] | {"cpu_temp": 100, "gpu_temp": 87}).items():
            put(rig.extra / ATTRS[k] / attr, n)
    sent = []

    def send(payload):
        sent.append(payload)
        execute(rig, payload)

    win = Window(app, rig, send)
    win.set_default_size(638, 730)
    win.present()
    wait(win)
    original = rig.state()
    assert win.fan_button.get_visible() and win.fan_button.get_sensitive()
    assert win.preset_choice.get_selected() == 1
    for index, mode in enumerate(("low-power", "balanced", "performance")):
        win.preset_choice.set_selected(index)
        win.copy_button.emit("clicked")
        assert win.base_mode == mode and win.state.mode == "custom"
        assert {k: row.spin.get_value() for k, row in win.rows.items()} == original.presets[mode]
        assert win.apply.get_sensitive() and not sent
    assert rig.state() == original and not rig.writes
    win.language_action.activate(GLib.Variant("s", "en"))
    assert win.copy_button.get_label() == "Copy" and win.preset_choice.get_selected() == 2
    assert "CPU" in win.rows["offset"].get_first_child().get_tooltip_text()
    assert win.scroll.get_hadjustment().get_upper() <= win.scroll.get_hadjustment().get_page_size() + 1
    win.rows["cpu_temp"].spin.set_value(92)
    pending = win.changes.copy()
    with patch.object(client, "preserve", side_effect=AssertionError("unexpected snapshot")):
        win.fetch(automatic=True)
        win.fan_button.emit("clicked")
        wait(win)
        assert len(sent) == 1 and sent[-1]["operation"] == "fan" and sent[-1]["data"] is True
        assert win.state.fan_full_speed and win.apply.get_sensitive() and not win.stale
        assert win.changes == pending and win.rows["cpu_temp"].spin.get_value() == 92
        assert rig.state().values() == original.values()
        win.language_action.activate(GLib.Variant("s", "ru"))
        assert "авто" in win.fan_button.get_label()
        win.fan_button.emit("clicked")
        wait(win)
        assert len(sent) == 2 and sent[-1]["operation"] == "fan" and sent[-1]["data"] is False
        assert rig.state() == original and win.changes == pending
        win.sender = lambda _: (_ for _ in ()).throw(RuntimeError("Отказ для проверки"))
        win.fan_button.emit("clicked")
        wait(win)
        assert not win.state.fan_full_speed and win.changes == pending and not win.stale
        put(rig.extra / "fan_full_speed", 1)
        win.fetch(automatic=True)
        wait(win)
        assert win.state.fan_full_speed and not win.stale and win.changes == pending
    win.sender = send
    win.apply.emit("clicked")
    wait(win)
    assert rig.state().fan_full_speed and rig.state().values() == original.values() | pending
    assert len(sent) == 3 and sent[-1]["operation"] == "limits"
    win.modes["balanced"].emit("clicked")
    wait(win)
    assert not win.fan_button.get_visible() and win.preset_choice is None and win.copy_button is None
    win.close()
    rig.close()
    pump()


def check_monitor_tabs(win, fan):
    """Keep collecting on Power and paint the completed history on return."""
    page = win.monitor
    page.buttons[3].set_active(True)
    timer, sampler = page.timer, page.sampler
    assert timer is not None and sampler is not None
    # Complete a read started on Monitoring after the user selects Power.
    with patch.object(page, "background") as background:
        page.poll()
        win.show_page("power")
        page.poll()
        background.assert_called_once()
        read, done = background.call_args.args
        put(fan / "fan2_input", "3200")
        done(read(), "")
        assert page.history[-1][1].gpu.fan_rpm == 3200
    wait(win)
    assert not page.active and win.bottom.get_visible() and win.menu.get_visible()
    start = len(page.history)
    put(fan / "fan2_input", "3500")
    with patch.object(page, "display", wraps=page.display) as display:
        pump(.1, lambda: len(page.history) >= start + 3 and not page.pending)
        display.assert_not_called()
    assert page.history[-1][1].gpu.fan_rpm == 3500
    assert page.gpu.fan.get_text() == "3100 об/мин"
    win.show_page("monitor")
    pump()
    assert page.timer == timer and page.sampler is sampler
    assert page.gpu.fan.get_text() == "3500 об/мин"
    assert page.plot.end == page.history[-1][0]
    assert [len(line) for line in page.plot.paths[1]] == [len(page.history)]
    win.show_page("power")
    wait(win)
    assert page.timer == timer and page.sampler is sampler
    win.set_visible(False)
    with patch.object(page, "background") as background:
        page.poll()
        background.assert_not_called()
    win.present()
    wait(win)
    assert page.timer == timer and page.sampler is sampler


def check():
    app = Adw.Application(application_id="org.example.LegionPowerTest", flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register(None)
    load_style()
    with tempfile.TemporaryDirectory() as config, patch.dict(os.environ, XDG_CONFIG_HOME=config):
        check_named_presets(app)
    check_universal_controls(app)
    check_custom_controls(app)
    rig = Rig()
    for key, n in {"spl": 70, "sppt": 85, "fppt": 102, "cross": 55, "ctgp": 80,
                   "boost": 0, "offset": 55, "gpu_to_cpu": 0, "cpu_temp": 100, "gpu_temp": 87}.items():
        put(rig.extra / ATTRS[key] / "profile_balanced", n)
    sent = []

    def fake_send(payload):
        sent.append(payload)
        execute(rig, payload)

    win = Window(app, rig, fake_send)
    win.present()
    wait(win)
    assert win.monitor.timer is None and not win.monitor.history
    assert len(win.rows) == 8 and len(win.modes) == 4 and not win.apply.get_sensitive()
    assert not win.fan_button.get_visible()
    win.preset_choice.set_selected(0)
    assert not win.copy_button.get_sensitive()
    win.preset_choice.set_selected(1)
    assert win.copy_button.get_sensitive()
    capture(win, "custom")
    win.rows["spl"].spin.set_value(59)
    assert win.changes == {"spl": 59}
    assert win.rows["spl"].scale.get_value() == 59
    assert win.apply.get_sensitive() and win.modes["balanced"].get_sensitive()
    win.rows["ctgp"].scale.set_value(73.0)
    assert win.rows["ctgp"].spin.get_value() == 75
    assert win.changes["ctgp"] == 75
    win.language_action.activate(GLib.Variant("s", "en"))
    assert win.apply.get_label() == "Apply" and win.apply.get_sensitive()
    assert win.stack.get_page(win.monitor).get_title() == "Monitoring"
    assert win.modes["low-power"].get_child().get_last_child().get_text() == "Quiet"
    assert win.rows["spl"].spin.get_value() == 59 and win.rows["ctgp"].spin.get_value() == 75
    assert win.rows["spl"].get_last_child().get_text() == "W"
    assert win.changes == {"spl": 59, "ctgp": 75}
    language_file = Path(os.environ["XDG_CONFIG_HOME"]) / "legion-power" / "language"
    assert language_file.read_text().strip() == "en"
    win.language_action.activate(GLib.Variant("s", "ru"))
    assert win.apply.get_label() == "Применить" and win.rows["spl"].get_last_child().get_text() == "Вт"
    assert language_file.read_text().strip() == "ru" and win.changes == {"spl": 59, "ctgp": 75}
    assert not sent and not rig.writes
    fan = rig.root / "class/hwmon/hwmon0"
    for key, value in (("name", "legion_power"), ("fan1_label", "CPU"), ("fan1_input", "0"),
                       ("fan2_label", "GPU"), ("fan2_input", "2700")):
        put(fan / key, value)
    win.show_page("monitor")
    pump(.4, lambda: bool(win.monitor.history))
    assert win.monitor.active and not win.bottom.get_visible() and not win.menu.get_visible()
    assert win.monitor.cpu.fan.get_text() == "0 об/мин"
    assert win.monitor.gpu.fan.get_text() == "2700 об/мин"
    win.monitor.pause.set_active(True)
    paused = tuple(win.monitor.history)
    win.show_page("power")
    wait(win)
    win.show_page("monitor")
    pump()
    assert win.monitor.timer is None and tuple(win.monitor.history) == paused
    assert win.monitor.pause.get_active() and "Пауза" in win.monitor.status.get_text()
    win.monitor.clear.emit("clicked")
    win.reload_page()
    win.save_custom()
    win.commit()
    assert not win.monitor.history and not sent and not rig.writes
    assert not client.snapshot_path("saved").exists()
    put(fan / "fan2_input", "3100")
    win.monitor.pause.set_active(False)
    pump(.4, lambda: not win.monitor.pending)
    assert win.monitor.gpu.fan.get_text() == "3100 об/мин"
    check_monitor_tabs(win, fan)
    assert not sent and not rig.writes and win.changes == {"spl": 59, "ctgp": 75}
    assert win.apply.get_sensitive()
    # Earlier versions kept a single named snapshot. It remains readable.
    client.save(client.snapshot_path("saved"), win.state, win.changes)
    win.reset.emit("clicked")
    assert not win.changes and not sent
    win.preview(client.snapshot_path("saved"))
    assert win.changes == {"spl": 59, "ctgp": 75}
    win.apply.emit("clicked")
    wait(win)
    assert len(sent) == 1 and win.state.values()["spl"] == 59
    win.preview(client.snapshot_path("previous"))
    assert win.changes == {"spl": 60, "ctgp": 65}
    win.discard()
    win.rows["spl"].scale.set_value(67)
    assert win.changes == {"spl": 67, "sppt": 67} and win.apply.get_sensitive()
    assert win.rows["fppt"].spin.get_value() == 70
    win.rows["spl"].spin.set_text("95")
    win.rows["spl"].spin.update()
    for k in ("spl", "sppt", "fppt"):
        row = win.rows[k]
        assert row.scale.get_value() == row.spin.get_value() == 95 and row.has_css_class("changed")
    assert win.changes == {"spl": 95, "sppt": 95, "fppt": 95}
    assert "SPL ≤ sPPT ≤ fPPT" in win.rows["fppt"].scale.get_tooltip_text()
    win.rows["fppt"].scale.set_value(70)
    assert win.changes == {"spl": 70, "sppt": 70} and win.apply.get_sensitive()
    assert not win.rows["fppt"].has_css_class("changed")
    assert len(sent) == 1 and rig.state().values()["spl"] == 59
    win.discard()
    assert not win.changes and not win.apply.get_sensitive()
    win.preview(None)
    assert win.changes["fppt"] == 102 and win.apply.get_sensitive()
    win.discard()
    win.rows["spl"].spin.set_value(58)
    win.modes["balanced"].emit("clicked")
    assert win.busy and not win.body.get_sensitive()
    wait(win)
    assert win.state.mode == "balanced" and len(sent) == 2 and sent[-1]["operation"] == "profile"
    assert not win.apply.get_visible() and not win.menu.get_visible()
    win.language_action.activate(GLib.Variant("s", "en"))
    assert win.metrics["spl"].get_text() == "70 W" and "Balanced" in win.status.get_text()
    assert win.draft and len(sent) == 2
    win.language_action.activate(GLib.Variant("s", "ru"))
    assert len(win.metrics) == 10 and win.metrics["ctgp"].get_text() == "80 Вт"
    assert win.metrics["boost"].get_text() == "0 Вт"
    capture(win, "balanced")
    win.fetch(automatic=True)
    win.modes["custom"].emit("clicked")
    wait(win)
    assert win.state.mode == "custom" and len(sent) == 3
    assert win.changes == {"spl": 58} and win.state.values()["spl"] == 59
    assert win.apply.get_visible() and win.apply.get_sensitive()
    win.sender = lambda _: (_ for _ in ()).throw(RuntimeError("Отказ для проверки"))
    win.modes["low-power"].emit("clicked")
    wait(win)
    assert win.modes["custom"].get_active() and not win.modes["low-power"].get_active()
    assert win.state.mode == "custom" and not win.busy and win.changes == {"spl": 58}
    win.sender = fake_send
    win.rows["spl"].spin.set_value(58)
    put(rig.dev / "profile", "low-power")
    win.fetch(automatic=True)
    wait(win)
    assert win.stale and not win.apply.get_sensitive()
    win.reset.emit("clicked")
    wait(win)
    assert not win.stale and not win.changes and win.state.mode == "low-power"
    put(rig.adapter / "online", 0)
    win.fetch(automatic=True)
    wait(win)
    assert not win.modes["custom"].get_sensitive()
    assert not win.modes["performance"].get_sensitive()
    capture(win, "battery")
    put(rig.adapter / "online", 1)
    put(rig.dev / "profile", "custom")
    win.fetch(automatic=True)
    wait(win)
    assert win.state.mode == "custom" and win.state.ac and "ctgp" in win.rows
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    win.rows["ctgp"].spin.set_value(85)
    win.set_default_size(706, 730)
    capture(win, "dark")
    assert len(sent) == 3
    # A read that finishes after the window closes must not append a sample.
    page = win.monitor
    pump(.05, lambda: not page.pending)
    with patch.object(page, "background") as background:
        page.poll()
        assert page.pending
        history = tuple(page.history)
        win.close()
        background.call_args.args[1](monitor.Sample(), "")
        assert not page.pending and tuple(page.history) == history
        assert page.timer is None and page.sampler is None and page.theme_handler is None
    rig.close()
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    check_availability()
    check_demo(app)
    native = Window(app, Hardware(), sender=lambda _: (_ for _ in ()).throw(AssertionError("real write")))
    native.present()
    wait(native)
    capture(native, "local")
    native.show_page("monitor")
    pump(.6, lambda: bool(native.monitor.history))
    assert not native.monitor.history[-1][1].simulated
    capture(native, "monitor-local")
    native.close()
    pump()
    assert native.monitor.timer is None
    assert not ERRORS
    print("GTK checks passed")


if __name__ == "__main__":
    def handler(t, value, tb):
        ERRORS.append(value)
        sys.__excepthook__(t, value, tb)
    sys.excepthook = handler
    with tempfile.TemporaryDirectory() as config:
        os.environ["XDG_CONFIG_HOME"] = config
        check()
