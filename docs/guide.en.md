# Legion Power user guide

[Русский](guide.md) · [Home](../README.en.md) · [Portable edition](portable.en.md) · [Build from source](build.en.md)

## Hardware support

Start with `legion-power status` or run `./tools/check-compat` from the source tree or portable archive. Both commands inspect what the current kernel and firmware expose. Neither command loads drivers or writes settings.

Legion Power looks for the Lenovo [GameZone](https://docs.kernel.org/wmi/devices/lenovo-wmi-gamezone.html) profile controller and [Other Mode](https://docs.kernel.org/wmi/devices/lenovo-wmi-other.html) firmware attributes. It reads limits, steps and write permissions from the running system. On machines with an older kernel, profiles or individual controls may be missing even when monitoring works. Distribution backports can affect the result.

| Configuration | Coverage |
|---|---|
| Legion R9000P ARX8, 82WM, BIOS LPCN62WW | Earlier releases tested on real hardware with Ubuntu 26.04, Linux 7.0, Ryzen 9 7945HX and RTX 4060. The DKMS module supplies additional controls and fan readings. |
| Gen 8–10 with AMD or Intel processors | Six simulated configurations cover different combinations of controls and missing features. Confirm support on the target device. |
| Other models | Standard Linux interfaces may work. A product name or GPU model alone does not establish support. |

For a local test without compatible hardware, run `legion-power demo intel-10`. Samples also include `amd-8`, `intel-8`, `amd-9`, `intel-9` and `amd-10`. The sample values stay in memory and never determine settings on a real laptop.

## Language and controls

Select **EN / RU** at the top left. The default uses the system language, falling back to English. A manual selection is saved under `$XDG_CONFIG_HOME/legion-power/language`, normally `~/.config/legion-power/language`. Switching language keeps unsaved edits and graph history. In demo mode the selection is temporary. To override the language for one command, run `legion-power --lang en status` or `legion-power --lang ru monitor`.

![Custom on the 82WM](screenshots/custom-en.png)

1. The **Power** tab shows the available profiles. Clicking a profile activates it immediately. Performance and Custom require AC power. Firmware may reset Custom values during a switch. Save your preset first.
2. In Custom, use the sliders, step buttons or numeric fields. Hover over a label for its source, range and step. **Apply** writes the pending changes and checks the result. **Revert** discards edits in the window.
3. Click **Save** or press `Ctrl+S` to create a preset. The top right menu previews the values before the last change, the original limits or factory defaults. Review them before clicking **Apply**.
4. **Ctrl+R** refreshes the readings and can discard pending edits. External changes such as Fn+Q can invalidate the current draft. The app blocks writes from a stale view.

The Custom editor links the CPU limits. Starting at **60 / 60 / 70 W**, raising the sustained limit to 65 W gives **65 / 65 / 70 W**. Raising it to 90 W brings all three limits to 90 W. Lowering the peak limit to 80 W then brings the other two down to 80 W.

Sliders and numeric fields respect each stage's step size and any read-only limits. CPU limits for combined CPU and GPU load form a separate group. Manual edits stay in the editor until you click **Apply**. On the command line, specify each change explicitly.

Standard profiles are read only. The app distinguishes firmware presets from limits reported by a running driver. On battery or under load, actual limits and measured consumption may differ from both.

## My presets

1. Connect AC power and select **Custom**. Adjust the limits or keep the current values. Click **Save** or press `Ctrl+S` and enter a name such as “Work”. The app saves all editable values, including thermal thresholds. Saving leaves the laptop's actual limits unchanged.
2. Create another preset such as “Gaming”. **Click a preset name** to apply and verify its limits immediately. Fan mode stays independent. If you have unsaved edits, you can save them first, discard them or cancel the switch.
3. A check mark identifies a preset that matches the laptop's current limits. Hover over the name to see its values. Click the arrow beside it and choose **Open in editor** to preview or edit the preset without applying it. Choose **Update from editor…** to replace its saved values. This menu also lets you rename or delete a preset.

The app stores presets by laptop model in `~/.config/legion-power/presets.json` and respects `XDG_CONFIG_HOME`. If you have a legacy `saved.json`, open **My preset** from the top right menu and press `Ctrl+S` to add it to the quick switches. If a BIOS or driver update changes the available limits, review the current values in the editor and update the preset.

Run these commands as a regular user. The `preset save` command reads the laptop's current limits. Use `--dry-run` to check a switch before applying it. Remove the flag to apply.

```sh
legion-power preset save "Work"
legion-power preset list
legion-power preset apply "Work" --dry-run
```

## Start from a factory profile

In Custom, choose **Quiet**, **Balanced** or **Performance** from **Start from** and click **Copy**. This fills the draft while keeping Custom active. Review power limits and thermal thresholds, make any edits, then click **Apply** to write them or **Revert** to restore the current readings.

The count shows how many editable values can be copied. Missing values and those outside the Custom range or step leave existing edits intact. The selector is hidden when no profile data is available. Copying a profile leaves the fans alone.

## Fan control

On **82WM with LPCN62WW and Linux 7.0.x**, install **legion-power-extra-dkms 0.5.0** and connect AC power. In Custom, click **Set fans to full speed** at the bottom of the window. Click **Full speed · Restore auto** to return control to the firmware. These actions take effect immediately and preserve pending edits, power limits and fan curves. Check actual RPM on the **Monitoring** tab. Both fans take a moment to change speed.

Use the same button to restore automatic control before leaving Custom. **Revert** only discards draft edits. The fan button is hidden if the firmware switch is unavailable. The CLI commands are `legion-power fans max` and `legion-power fans auto`. Add `--dry-run` to validate an action without writing.

## Monitoring

Open **Monitoring** with **Alt+2** to start sampling about once a second. Return to **Power** with **Alt+1**. Sampling continues without redrawing the hidden graph. When you return to **Monitoring**, the graph shows up to one minute of readings held in memory. Hover over a point for the values at that time.

Use the buttons next to the time to pause sampling or clear the graphs. A manual pause stays in effect across tabs. Sampling also pauses while the window is minimized and stops when you close it. Missing readings leave gaps in the graph.

When available, **CCD1** and **CCD2** show individual chiplet temperatures to the right of the main CPU temperature. Each reading disappears independently if its sensor stops responding.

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
| `offset` | CPU power threshold that triggers GPU power adjustments on AC. Use cTGP for the GPU power limit. |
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

When leaving an editable Custom profile or writing its limits, the app keeps `initial.json` and `previous.json` in its configuration directory. The helper validates the hardware, power source, profile, limits and steps again before writing. If a change fails, it attempts to restore its own writes in reverse order. A profile change or loss of AC power can interrupt this. Refresh and verify each value before restoring a preset.

## Authorization and drivers

Launch the GUI as a regular user. The system package installs a privileged helper. It first tries non-interactive sudo, then a desktop Polkit agent if the helper could not start. `legion-power auth-check` tests authorization without firmware access. If the driver is disabled, check why before using **Connect** or `legion-power driver`. Loading a module lasts until reboot and leaves startup configuration unchanged.

### Install DKMS

**Legion Gen 8–10 on AMD or Intel, Linux 6.17–7.x, x86-64.** Each distribution has one optional `legion-power-extra-dkms` 0.5.0 package for these models. DKMS builds the source for each target kernel with matching headers. Use just the application if the native interfaces meet your needs.

Check `uname -r` and run `./tools/check-compat` from the portable archive. Discovery requires a recognized Legion family in DMI and firmware that exposes GameZone, Other Mode and CAP01. The stock GameZone driver handles profiles. The GPU power controls use Lenovo's NVIDIA interface.

Download both packages for your distribution and `SHA256SUMS` from the [0.8.0 release](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.8.0). In that directory run `sha256sum --check --ignore-missing SHA256SUMS` and confirm that **both** packages appear with `OK`.

**Ubuntu, Mint, Debian**

```sh
sudo apt install dkms build-essential "linux-headers-$(uname -r)" \
  ./legion-power_0.8.0_all.deb ./legion-power-extra-dkms_0.5.0_all.deb
```

**Fedora**

```sh
sudo dnf install dkms "kernel-devel-$(uname -r)" \
  ./legion-power-0.8.0-1.noarch.rpm ./legion-power-extra-dkms-0.5.0-1.noarch.rpm
```

**Arch Linux**

```sh
sudo pacman -S --needed dkms linux-headers
sudo pacman -U ./legion-power-0.8.0-1-any.pkg.tar.zst \
  ./legion-power-extra-dkms-0.5.0-1-any.pkg.tar.zst
```

For `linux-lts` use `linux-lts-headers`. Other kernels require their corresponding headers. If you have updated the kernel, boot it first.

**Connect on any of the three distributions**

```sh
dkms status
legion-power driver
legion-power status
```

Check for `legion-power-extra/0.5.0` on your running kernel. If an old module is still loaded, restore automatic fan control, close the app and reboot. With Secure Boot, DKMS needs a trusted signing key. If you see `Key was rejected by service`, check your distribution's key enrollment instructions, such as [Ubuntu Secure Boot](https://documentation.ubuntu.com/security/security-features/platform-protections/secure-boot/).

**Connect** or `legion-power driver` loads the available modules for this boot. The app leaves startup policy, profiles and limits unchanged. Use `legion-power status` for read-only inspection. Avoid `legion-power probe`, `tools/check-gpu` and `tools/install-and-check` during routine diagnostics. These commands can change limits.

### How discovery works

- The module adapts [Linux 7.2 Other Mode](https://github.com/torvalds/linux/blob/v7.2/drivers/platform/x86/lenovo/wmi-other.c#L1326-L1377) and the [Lenovo capability table format](https://github.com/torvalds/linux/blob/v7.2/drivers/platform/x86/lenovo/wmi-capdata.h). It identifies records by ID, reads bounds and increments, and checks current values separately. Discovery never issues a test write.
- The app keeps working native controls, checks permissions and increments against the firmware, and fills gaps from the companion module. On Linux 6.x a native CPU slot can return zero below a positive minimum. The app can then use the companion if both interfaces allow writes and agree on the range and step. Read-only controls stay read-only.
- The mode bytes `0xff` and `0x00` can differ between a capability row and its value. When a zero is valid but the address remains ambiguous, the app displays the reading with editing disabled. The address for a zero Boost is known on 82WM with LPCN62WW.
- Custom limits require AC power. The separate full-speed fan command remains restricted to **82WM with LPCN62WW and Linux 7.0.x**. Up to four tachometers are detected independently. QEMU testing with Ubuntu, Fedora and Arch kernels covers synthetic WMI devices. Each real BIOS still needs confirmation.

## Uninstall

Restore automatic fan control and any saved limits you need before uninstalling. Removing software leaves firmware settings unchanged. Use `sudo apt remove legion-power`, `sudo dnf remove legion-power` or `sudo pacman -R legion-power`. To remove the DKMS module, use the same command with the package name `legion-power-extra-dkms`. Reboot to unload any remaining instance.

## Technical references

The project uses Linux [platform profiles](https://github.com/torvalds/linux/blob/v7.0/drivers/acpi/platform_profile.c), [powercap](https://docs.kernel.org/power/powercap/powercap.html) and [hwmon](https://docs.kernel.org/hwmon/sysfs-interface.html). The [Windows Lenovo Legion Toolkit](https://github.com/LenovoLegionToolkit-Team/LenovoLegionToolkit) and [LenovoLegionLinux](https://github.com/johnfanv2/LenovoLegionLinux) are useful references for profile behavior and model coverage.
