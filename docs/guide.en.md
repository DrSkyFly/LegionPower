# Legion Power user guide

[Русский](guide.md) · [Home](../README.en.md) · [Portable edition](portable.en.md) · [Build from source](build.en.md)

## Hardware support

Start with `legion-power status` or run `./tools/check-compat` from the source tree or portable archive. Both commands inspect what the current kernel and firmware expose. Neither command loads drivers or writes settings.

Legion Power looks for the Lenovo [GameZone](https://docs.kernel.org/wmi/devices/lenovo-wmi-gamezone.html) profile controller and [Other Mode](https://docs.kernel.org/wmi/devices/lenovo-wmi-other.html) firmware attributes. It reads limits, steps and write permissions from the running system. On machines with an older kernel, profiles or individual controls may be missing even when monitoring works. Distribution backports can affect the result.

| Configuration | Coverage |
|---|---|
| Legion R9000P ARX8, 82WM, BIOS LPCN62WW | Physical testing on Ubuntu 26.04, Linux 7.0, Ryzen 9 7945HX and RTX 4060. The optional module below supplies additional controls and fan readings. |
| Gen 8–10 with AMD or Intel processors | Six simulated configurations cover different combinations of controls and missing features. Confirm support on the target device. |
| Other models | Standard Linux interfaces may work. A product name or GPU model alone does not establish support. |

For a local test without compatible hardware, run `legion-power demo intel-10`. Samples also include `amd-8`, `intel-8`, `amd-9`, `intel-9` and `amd-10`. The sample values stay in memory and never determine settings on a real laptop.

## Language and controls

Select **EN / RU** at the top left. The default uses the system language, falling back to English. A manual selection is saved under `$XDG_CONFIG_HOME/legion-power/language`, normally `~/.config/legion-power/language`. Switching language keeps unsaved edits and graph history. In demo mode the selection is temporary. To override the language for one command, run `legion-power --lang en status` or `legion-power --lang ru monitor`.

![Custom on the 82WM](screenshots/custom-en.png)

1. The **Power** tab shows the available profiles. Clicking a profile activates it immediately. Performance and Custom require AC power. Firmware may reset Custom values during a switch. Save your preset first.
2. In Custom, use the sliders, step buttons or numeric fields. Hover over a label for its source, range and step. **Apply** writes the pending changes and checks the result. **Revert** discards edits in the window.
3. **Ctrl+S** saves a local preset. The top right menu previews your preset, the values before the last change, the original limits or factory defaults. Review the preview before applying.
4. **Ctrl+R** refreshes the readings and can discard pending edits. External changes such as Fn+Q can invalidate the current draft. The app blocks writes from a stale view.

Standard profiles are read only. The app distinguishes firmware presets from limits reported by a running driver. On battery or under load, actual limits and measured consumption may differ from both.

## Monitoring

Open **Monitoring** with **Alt+2**. Return to **Power** with **Alt+1**. Sampling runs about once a second while the tab is visible and the window is not minimized. The graph holds up to one minute of data in memory. Hover over a point for the values at that time. The buttons next to the time pause sampling and clear graph history.

![Live temperatures and fan speeds](screenshots/monitor-en.png)

- CPU power uses changes in the package energy counter over elapsed time when readable, or a hardware power sensor. CPU clocks are sampled from available CPUFreq policies.
- A single active NVIDIA device can supply measurements through `nvidia-smi`. A suspended device is skipped. AMD and Intel readings depend on the interfaces provided by the driver.
- Fan speeds use actual tachometer readings from hwmon. The app keeps zero readings and hides missing channels. A triangle marks an active alarm reported by a sensor. Hover over its row to see the source and available threshold.
- Battery power refers to charging or discharging the battery. It can read zero while the laptop draws power from an AC adapter.

![Measured CPU and GPU power](screenshots/watts-en.png)

## Custom settings

| CLI key | What it controls |
|---|---|
| `spl`, `sppt`, `fppt`, `ipl` | Sustained, short-term, peak and instantaneous CPU power. Intel aliases are `pl1` through `pl4`. |
| `apu_spl`, `tau` | Sustained APU power and CPU averaging window. Tau is in seconds. |
| `cross`, `spl_cl`, `sppt_cl`, `fppt_cl`, `ipl_cl` | CPU power when the GPU is also under load. |
| `ctgp`, `bpl` | Configurable and base GPU power limits. |
| `boost`, `gpu_to_cpu` | Power shared from CPU to GPU or in the opposite direction. |
| `offset` | Target power offset on AC. |
| `cpu_temp`, `gpu_temp` | Thermal thresholds in °C at which firmware may reduce power. Other limits may take effect first. |

Power values are in watts. Use the supported ranges for your machine. Adding the settings together does not predict actual power draw.

## Command line and recovery

```sh
legion-power status --json
legion-power monitor --watch
legion-power monitor --json
legion-power save my-custom.json
legion-power profile balanced --dry-run
legion-power set spl=60 sppt=60 fppt=70 --dry-run
legion-power restore my-custom.json --dry-run
legion-power defaults --dry-run
```

Press **Ctrl+C** to stop watching. JSON uses `null` for unavailable numeric readings. The example values are specific to one machine. Remove `--dry-run` only if you intend to change the laptop. The profile IDs are `low-power`, `balanced`, `performance` and `custom`. Switching profiles and applying limits are separate operations.

When leaving an editable Custom profile or writing its limits, the app keeps `initial.json` and `previous.json` in its configuration directory. The named preset is `saved.json`. The helper validates the hardware, power source, profile, limits and steps again before writing. If a change fails, it attempts to restore its own writes in reverse order. A profile change or loss of AC power can interrupt this. Refresh and verify each value before restoring a preset.

## Authorization and drivers

Launch the GUI as a regular user. The system package installs a privileged helper. It first tries non-interactive sudo, then a desktop Polkit agent if the helper could not start. `legion-power auth-check` tests authorization without firmware access. If the driver is disabled, check why before using **Connect** or `legion-power driver`. Loading a module lasts until reboot and leaves startup configuration unchanged.

### Optional module for 82WM

Use this package **only if all three checks match**. Run `./tools/check-compat` and look for model `82WM`, BIOS `LPCN62WW` and Linux `7.0.x`. If the module is already installed at version 0.3.0, only the app needs an update.

Download the [application and optional DKMS package](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.5.0) into one directory. Verify their hashes against `SHA256SUMS`. With Secure Boot enabled the DKMS signing key must be enrolled. See [Ubuntu's Secure Boot documentation](https://documentation.ubuntu.com/security/security-features/platform-protections/secure-boot/).

```sh
sudo apt install dkms build-essential "linux-headers-$(uname -r)"
sudo apt install ./legion-power_0.5.0_all.deb ./legion-power-extra-dkms_0.3.0_all.deb
legion-power driver
legion-power status
```

Avoid `legion-power probe`, `tools/check-gpu` and the no-argument `tools/install-and-check` during routine diagnostics. These hardware tests can change actual limits.

## Uninstall

Restore a preset first if needed. Removing an application package leaves firmware settings unchanged. Remove the optional module, if present, with `sudo apt remove legion-power-extra-dkms`. To remove the app use `sudo apt remove legion-power`, `sudo dnf remove legion-power` or `sudo pacman -R legion-power`.

## Technical references

The project uses Linux [platform profiles](https://github.com/torvalds/linux/blob/v7.0/drivers/acpi/platform_profile.c), [powercap](https://docs.kernel.org/power/powercap/powercap.html) and [hwmon](https://docs.kernel.org/hwmon/sysfs-interface.html). The [Windows Lenovo Legion Toolkit](https://github.com/LenovoLegionToolkit-Team/LenovoLegionToolkit) and [LenovoLegionLinux](https://github.com/johnfanv2/LenovoLegionLinux) are useful references for profile behavior and model coverage.
