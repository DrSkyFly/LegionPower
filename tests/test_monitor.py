"""Read-only telemetry on a private sysfs/procfs. Never invokes nvidia-smi."""
from dataclasses import asdict
import io
import json
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

from legion_power import cli, monitor as m
from tests.hardware_fixture import put


class PresentationTest(TestCase):
    def test_missing_readings_are_silent_but_remain_in_json(self):
        data = m.Sample(gpu_status="Видеокарта спит", note="Для оборотов нужен модуль",
                        gpu=m.Chip(total_mib=8192), used_mib=8000,
                        battery=m.Battery("Unknown", None, None, None, None))
        self.assertEqual(len(m.describe(data).splitlines()), 1)
        with patch.object(m, "Sampler") as sampler, patch.object(m.time, "sleep"), \
                patch("sys.stdout", io.StringIO()) as out:
            sampler.return_value.read.return_value = data
            self.assertEqual(m.run_cli(as_json=True), 0)
            reply = json.loads(out.getvalue())
        self.assertIsNone(reply["cpu"]["fan_rpm"])
        self.assertEqual(reply["gpu_status"], data.gpu_status)
        self.assertEqual(reply["note"], data.note)

    def test_partial_readings_and_valid_zeroes(self):
        data = m.Sample(cpu=m.Chip(usage_pct=0, fan_rpm=0),
                        gpu=m.Chip(power_limit_w=90),
                        battery=m.Battery("Unknown", None, 0, None, 0),
                        sensors=[m.Sensor("Корпус", 0, "об/мин", "hwmon")])
        self.assertEqual(m.describe(data).splitlines()[1:], [
            "CPU   0 %  ·  вентилятор 0 об/мин", "Лимит GPU  90,0 Вт",
            "Батарея  0,0 Вт  ·  циклы 0", "Корпус  0 об/мин"])
        self.assertEqual(m.battery_values(m.Battery("Full", 100, None, None, None)),
                         ("100 %", "Заряжена", "", "", ""))


class CountersTest(TestCase):
    def measure(self, energy=(10, 41000010), ticks=((200, 80), (300, 100)), elapsed=1,
                maximum=65532610987, zones=('a','a')):
        measures = m.Counters()
        cpu = m.Chip()
        for i in range(2):
            stamp = 1 + i * elapsed
            raw = (zones[i], energy[i], maximum) if energy[i] is not None else None
            measures.update(stamp, ticks[i], raw, cpu)
            if not i:
                self.assertIsNone(cpu.power_w)
                self.assertIsNone(cpu.usage_pct)
        return cpu

    def test_joules_over_seconds_and_cpu_utilization(self):
        cpu = self.measure(elapsed=2)
        self.assertEqual((cpu.power_w, cpu.usage_pct), (20.5, 80.0))
        self.assertEqual(self.measure(ticks=((0,0),(100,100))).usage_pct, 0)
        self.assertEqual(self.measure(ticks=((0,0),(100,0))).usage_pct, 100)

    def test_counter_wrap_and_reset(self):
        self.assertEqual(self.measure((990000000, 30000000), maximum=1000000000).power_w, 40)
        self.assertIsNone(self.measure((5600000, 0), maximum=1000000000).power_w)
        self.assertIsNone(self.measure((990000000, 30000000), maximum=None).power_w)
        self.assertIsNone(self.measure(zones=('a','b')).power_w)
        self.assertIsNone(self.measure((None, 2000000)).power_w)
        self.assertIsNone(self.measure((2000000, None)).power_w)
        self.assertIsNone(self.measure((0, 600000000)).power_w)
        for dt in (0, 0.02, -1, 120):
            self.assertIsNone(self.measure(elapsed=dt).power_w)
            self.assertIsNone(self.measure(elapsed=dt).usage_pct)
        for ticks in (((1,1),(1,1)), ((5,2),(6,4)), (None, (10,2)), ((9,4),(1,0))):
            self.assertIsNone(self.measure(ticks=ticks).usage_pct)


class MonitorTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.hwmon = self.root / "class/hwmon"
        self.proc = self.root / "proc"
        self.nv = self.root / "bus/pci/drivers/nvidia/0000:01:00.0"
        self.power = self.root / "class/power_supply"
        self.meter = m.Sampler(self.root)
        sub = patch.object(m.subprocess, "run", side_effect=AssertionError("unexpected child"))
        self.cmd = sub.start()
        self.addCleanup(sub.stop)

    def chip(self, index, name, **files):
        base = self.hwmon / ("hwmon" + str(index))
        put(base / "name", name)
        for key, value in files.items():
            put(base / key, value)
        return base

    def test_empty_sysfs_and_invalid_files(self):
        self.assertEqual(self.meter.read(), m.Sample())
        put(self.proc / "stat", "cpu -99 invalid")
        put(self.proc / "meminfo", "MemTotal: 20 kB\nMemAvailable: 9999 kB")
        self.chip(1, "k10temp", temp1_input=255000, temp2_input=-273150, temp3_input="???")
        self.chip(2, "nvme", temp1_input=23000, temp1_fault=1)
        self.chip(3, "other", fan1_input="?", fan2_input=999999, fan3_fault=1, fan3_input=0)
        self.chip(4, "spd5118", temp1_enable=0, temp1_input=66000)
        self.assertEqual(self.meter.read(), m.Sample())
        self.cmd.assert_not_called()

    def test_amd_package_power_frequency_and_temp(self):
        proc = self.proc / "stat"
        put(proc, "cpu  10 5 10 100 0 0 0 0 10 1\ncpu0 0 0 0 0")
        put(self.proc / "meminfo", "MemTotal:     8192 kB\nMemAvailable:     2048 kB")
        self.chip(3, "k10temp", temp1_input=70250, temp1_label="Tctl",
                  temp3_input=69000, temp3_label="Tccd1")
        rapl = self.root / "class/powercap/intel-rapl:0"
        put(rapl / "name", "package-0")
        put(rapl / "energy_uj", 3000000)
        put(rapl / "enabled", 0)
        put(rapl / "max_energy_range_uj", 66000000000)
        put(rapl.with_name("intel-rapl:0:0") / "name", "core")
        put(rapl.with_name("intel-rapl:0:0") / "energy_uj", 2000000)
        zone = self.root / "devices/system/cpu/cpufreq"
        put(zone / "policy0/cpuinfo_avg_freq", "3200000")
        put(zone / "policy0/scaling_cur_freq", "4900000")
        put(zone / "policy1/cpuinfo_avg_freq", "4100000")
        with patch.object(m, "elapsed_time", side_effect=[2, 3]):
            self.meter.prime()
            put(proc, "cpu  30 5 10 170 10 0 0 0 15 1")
            put(rapl / "energy_uj", 42000000)
            got = self.meter.read()
        self.assertEqual(got.cpu.usage_pct, 20)
        self.assertEqual(got.cpu.power_w, 39)
        self.assertEqual(got.cpu.temp_c, 70.25)
        self.assertEqual((got.cpu.clock_mhz, got.cpu.clock_peak_mhz), (3650, 4100))
        self.assertEqual((got.used_mib, got.total_mib), (6, 8))
        self.assertEqual(got.sensors[0].name, "CPU · CCD1")

    def test_intel_and_unreadable_rapl(self):
        self.chip(1, "coretemp", temp1_label="Core 0", temp1_input=83000,
                  temp2_label="Package id 0", temp2_input=85000, power1_average=56321000)
        put(self.root / "devices/system/cpu/cpufreq/policy0/scaling_cur_freq", 4300000)
        put(self.root / "class/powercap/intel-rapl:0/name", "package-0")
        data = self.meter.read()
        self.assertEqual(data.cpu.temp_c, 85)
        self.assertEqual(data.cpu.clock_mhz, 4300)
        self.assertEqual(data.cpu.power_w, 56.32)
        self.assertEqual(data.sensors[0].value, 83)
        self.cmd.assert_not_called()

    def test_native_fan_mapping_zero_and_disappearance(self):
        put(self.root / "class/dmi/id/product_name","82WM")
        put(self.root / "class/dmi/id/bios_version","LPCN62WW")
        board = self.chip(1, "lenovo_wmi_other", fan1_input=0, fan2_input=3600,
                          fan2_target=4000, fan2_div=100, fan3_input=2500)
        got = self.meter.read()
        self.assertEqual((got.cpu.fan_rpm, got.gpu.fan_rpm), (0,3600))
        self.assertEqual(got.sensors[0].value, 2500)
        put(board / "fan2_input","invalid")
        self.assertIsNone(self.meter.read().gpu.fan_rpm)
        put(self.root / "class/dmi/id/bios_version","LPCN63WW")
        got = self.meter.read()
        self.assertIsNone(got.cpu.fan_rpm)
        self.assertEqual(got.sensors[0].name, "Вентилятор 1")
        self.assertEqual(got.sensors[0].value, 0)

    def test_dkms_fans_and_generic_labels(self):
        board = self.chip(2, "legion_power", fan1_input=3100, fan1_label="CPU",
                          fan2_input=3400, fan2_label="GPU")
        put(board / "fan3_target", 2800)
        got = self.meter.read()
        self.assertEqual((got.cpu.fan_rpm, got.gpu.fan_rpm), (3100, 3400))
        self.assertFalse(got.sensors)
        put(board / "fan2_fault", 1)
        self.assertIsNone(self.meter.read().gpu.fan_rpm)
        put(board / "name", "other_board")
        put(board / "fan1_label", "GPU fan")
        self.assertEqual(self.meter.read().gpu.fan_rpm, 3100)

    def test_partial_native_tachometers_do_not_hide_companion_channels(self):
        self.chip(1, "legion_power", fan1_input=2100, fan2_input=2650, fan3_input=3100, fan4_input=0)
        self.chip(3, "lenovo_wmi_other", fan1_input=0, fan2_input=1300, fan2_fault=1)
        got = self.meter.read()
        self.assertEqual([s.name for s in got.sensors], ["Вентилятор " + str(i) for i in range(1, 5)])
        self.assertEqual([s.value for s in got.sensors], [0, 2650, 3100, 0])
        self.assertIsNone(got.cpu.fan_rpm)
        self.assertIsNone(got.gpu.fan_rpm)

    def test_ram_disk_and_wifi_sensors(self):
        self.chip(1, "nvme",temp1_input=35100,temp1_label="Composite",temp3_input=51900)
        self.chip(2, "spd5118",temp1_input=57000,temp1_max_alarm=1,temp1_max=55000)
        self.chip(3, "mt7921_phy0",temp1_input=44000)
        self.chip(4, "nvme",temp1_input=45000)
        got = self.meter.read().sensors
        self.assertEqual(len(got), 5)
        self.assertEqual([s.name for s in got], ["SSD 1", "SSD 1 · temp3", "ОЗУ 1", "Wi-Fi", "SSD 2"])
        self.assertTrue(got[2].high)
        self.assertEqual(got[2].limit_c, 55)
        self.assertFalse(got[0].high)

    def test_profile_and_battery_measurement(self):
        p = self.root / "class/platform-profile/platform-profile-0"
        put(p / "name", "lenovo-wmi-gamezone")
        put(p / "profile", "balanced")
        put(self.power / "power/type", "Mains")
        put(self.power / "power/online", 0)
        put(self.power / "mouse/type", "Battery")
        put(self.power / "mouse/scope", "Device")
        bat = self.power / "unit"
        for k, v in (("type", "Battery"), ("capacity", 50), ("charge_full_design", 10000000),
                     ("charge_full", 9800000), ("status","Discharging"), ("current_now",-1200000),
                     ("voltage_now", 16000000), ("cycle_count",26), ("serial_number","PRIVATE")):
            put(bat / k,v)
        got = self.meter.read()
        self.assertFalse(got.ac)
        self.assertEqual(got.profile, "balanced")
        self.assertEqual(got.battery, m.Battery("Discharging",50,19.2,98,26))
        self.assertNotIn("PRIVATE", json.dumps(asdict(got)))
        put(bat / "power_now",0)
        self.assertEqual(self.meter.read().battery.power_w, 0)
        put(bat / "present",0)
        self.assertIsNone(self.meter.read().battery)

    def test_amd_gpu_and_sleep(self):
        card = self.chip(1, "amdgpu", temp1_input=61500, freq1_input=2025000000, power1_average=35700000)
        put(card / "device/gpu_busy_percent", 45)
        put(card / "device/mem_info_vram_used", 500 * 2**20)
        put(card / "device/mem_info_vram_total", 8 * 2**30)
        gpu = self.meter.read().gpu
        self.assertEqual((gpu.temp_c, gpu.clock_mhz, gpu.power_w), (61.5, 2025, 35.7))
        self.assertEqual((gpu.usage_pct, gpu.used_mib, gpu.total_mib), (45,500,8192))
        put(card / "device/power/runtime_status", "suspended")
        self.assertEqual(self.meter.read().gpu, m.Chip())

    def test_no_wakeup_or_mixed_gpu(self):
        self.chip(1, "amdgpu",temp1_input=62000,fan1_input=1500)
        for state in ("suspended","suspending","unknown",""):
            put(self.nv / "power/runtime_status", state)
            self.assertEqual(self.meter.read().gpu, m.Chip())
        put(self.nv / "power/runtime_status", "active")
        with patch.object(m.os, "geteuid", return_value=0):
            self.assertIsNone(self.meter.read().gpu.power_w)
        put(self.nv.with_name("0000:03:00.0") / "power/runtime_status","active")
        self.assertIsNone(self.meter.read().gpu.power_w)
        self.cmd.assert_not_called()

    @patch.object(m.os, "geteuid", return_value=1000)
    def test_nvidia_query_and_current_draw(self, uid):
        put(self.nv / "power/runtime_status", "active")
        self.cmd.side_effect = None
        self.cmd.return_value.stdout = b"63.52, 97, 2345, 8001, 5674, 8188, 92.4, 110.0\n"
        data = self.meter.read()
        gpu = data.gpu
        self.assertEqual((gpu.temp_c,gpu.usage_pct,gpu.clock_mhz,gpu.memory_mhz), (63.52,97,2345,8001))
        self.assertEqual((gpu.used_mib,gpu.total_mib,gpu.power_w,gpu.power_limit_w),(5674,8188,92.4,110))
        self.assertIsNone(gpu.fan_rpm)
        self.cmd.assert_called_once()
        self.assertEqual(self.cmd.call_args.args[0][0], "/usr/bin/nvidia-smi")
        self.assertNotIn("fan.speed", str(self.cmd.call_args.args[0]))
        self.assertEqual(self.cmd.call_args.kwargs["timeout"],1.5)
        self.assertIn("92,4 Вт",m.describe(data))

    @patch.object(m.os, "geteuid", return_value=1000)
    def test_nvidia_timeout_missing_field_or_invalid_reply(self, uid):
        put(self.nv / "power/runtime_status", "active")
        self.cmd.side_effect = None
        self.cmd.return_value.stdout=b"N/A, NaN, 350, [N/A], 9000, 0, inf, 99.9"
        gpu = self.meter.read().gpu
        self.assertIsNone(gpu.power_w)
        self.assertIsNone(gpu.usage_pct)
        self.assertEqual((gpu.clock_mhz,gpu.power_limit_w), (350,99.9))
        for row in (b"xx",b"1,2,3\n4,5,6,7,8,9",b"\xff"):
            self.cmd.return_value.stdout=row
            self.assertFalse(self.meter.read().gpu.power_w)
        for error in (subprocess.TimeoutExpired("test", 1.5),FileNotFoundError(),PermissionError()):
            self.cmd.side_effect=error
            self.assertEqual(self.meter.read().gpu,m.Chip())

    def test_cli_no_privileged_operations(self):
        sample = m.example(10,"custom")
        with patch("legion_power.client.send", side_effect=AssertionError("sender")), \
                patch("legion_power.cli.Hardware", side_effect=AssertionError("WMI")), \
                patch.object(m, "Sampler") as sampler, patch.object(m.time,"sleep"), \
                patch("sys.stdout",io.StringIO()) as out:
            sampler.return_value.read.return_value=sample
            self.assertEqual(cli.run(cli.parser().parse_args(["monitor","--json"])),0)
            self.assertEqual(json.loads(out.getvalue())["cpu"]["power_w"],sample.cpu.power_w)
            sampler.return_value.read.side_effect=[sample,KeyboardInterrupt()]
            self.assertEqual(cli.run(cli.parser().parse_args(["monitor","--watch"])),0)
            self.assertIn("CPU",out.getvalue())
