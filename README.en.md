# Legion Power

**English** · [Русский](README.md) · [Download 0.7.1](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.7.1) · [User guide](docs/guide.en.md) · [Build from source](docs/build.en.md)

[![Checks](https://github.com/DrSkyFly/LegionPower/actions/workflows/check.yml/badge.svg)](https://github.com/DrSkyFly/LegionPower/actions/workflows/check.yml)

**Power profiles and live monitoring for Lenovo Legion laptops on Linux.** Switch profiles with one click, set CPU and GPU power limits in Custom, and track temperatures, clock speeds and fan speeds from a GTK window or the terminal.

| Custom limits | Power draw over the last minute |
|:---:|:---:|
| [![CPU and GPU power limits and thermal thresholds](docs/screenshots/custom-en.png)](docs/screenshots/custom-en.png) | [![Live CPU and GPU power graph](docs/screenshots/watts-en.png)](docs/screenshots/watts-en.png) |

These screenshots show a Legion R9000P ARX8 with a Ryzen 9 7945HX and GeForce RTX 4060. Click either image for the full size. The settings shown are specific to that machine.

**New in 0.7.1** · The Custom editor links the CPU sliders. Raising the sustained limit above the short-term or peak limit brings those limits up with it. Changes take effect when you click **Apply**. To upgrade from 0.7.0, install just the new app.

The optional **DKMS module 0.5.0** discovers power limits, increments and temperature thresholds on AMD and Intel Legion Gen 8–10 laptops. It adapts the detection logic from [Linux 7.2](https://github.com/torvalds/linux/blob/v7.2/drivers/platform/x86/lenovo/wmi-other.c#L1326-L1377). Each laptop supplies its own settings through firmware tables.

## Install

Choose your distribution below. Start with the app if the stock kernel already provides the settings you need. For additional controls, download the DKMS module from the same row. Follow the [installation instructions for your distribution](docs/guide.en.md#install-dkms).

| Distribution | App 0.7.1 | DKMS module 0.5.0 |
|---|---|---|
| Ubuntu, Mint, Debian | [App DEB](https://github.com/DrSkyFly/LegionPower/releases/download/v0.7.1/legion-power_0.7.1_all.deb) | [Module DEB](https://github.com/DrSkyFly/LegionPower/releases/download/v0.7.1/legion-power-extra-dkms_0.5.0_all.deb) |
| Fedora | [App RPM](https://github.com/DrSkyFly/LegionPower/releases/download/v0.7.1/legion-power-0.7.1-1.noarch.rpm) | [Module RPM](https://github.com/DrSkyFly/LegionPower/releases/download/v0.7.1/legion-power-extra-dkms-0.5.0-1.noarch.rpm) |
| Arch Linux | [App for pacman](https://github.com/DrSkyFly/LegionPower/releases/download/v0.7.1/legion-power-0.7.1-1-any.pkg.tar.zst) | [Module for pacman](https://github.com/DrSkyFly/LegionPower/releases/download/v0.7.1/legion-power-extra-dkms-0.5.0-1-any.pkg.tar.zst) |
| Portable | [Archive with diagnostics](https://github.com/DrSkyFly/LegionPower/releases/download/v0.7.1/legion-power-0.7.1.tar.xz) | — |

Download [SHA256SUMS](https://github.com/DrSkyFly/LegionPower/releases/download/v0.7.1/SHA256SUMS) alongside your package. Run `sha256sum --check --ignore-missing SHA256SUMS` and check that the chosen file is listed as `OK`.

After installation, run `legion-power` as a regular user or launch **Legion Power** from your application menu. Select **English**, **Русский** or the system language in the upper left corner.

> DKMS needs Linux 6.17–7.x on x86-64, matching kernel headers and compatible Lenovo WMI firmware. After installation, click **Connect** or run `legion-power driver`. The module loads on demand alongside the stock drivers. **Full fan speed** remains limited to 82WM with LPCN62WW and Linux 7.0.x.

## Check your laptop

The portable archive lets you inspect the available controls without administrator access or firmware writes.

```sh
tar -xf legion-power-0.7.1.tar.xz
cd legion-power-0.7.1
./tools/check-compat
./legion-power status
./legion-power monitor
```

Legion Power discovers GameZone profiles and Other Mode controls through Linux kernel interfaces. Availability depends on your BIOS, kernel, profile and power source.

- Earlier versions were tested on **82WM / LPCN62WW** running Ubuntu 26.04. The new module was tested in QEMU using distribution kernels and synthetic firmware. [Test coverage](docs/verification.md)
- Tests also cover simulated **Gen 8–10 AMD and Intel** configurations. Check each machine individually. See the [compatibility guide](docs/guide.en.md#hardware-support).
- The GUI requires Python 3.10+, PyGObject, GTK 4.14+ and libadwaita 1.5+. Install the system package to change settings. This is an independent project with no affiliation to Lenovo.

## First use

1. **Power** shows available profiles. Clicking a profile activates it immediately. If you have already tuned Custom, save your preset from the menu or press `Ctrl+S` before switching.
2. Connect AC power and choose **Custom** to edit limits. Review the values and click **Apply**.
3. Press `Alt+2` for **Monitoring** and choose a graph. The view hides missing sensors and keeps valid zero readings. Press `Alt+1` to return.

[![Temperature history and real fan readings](docs/screenshots/monitor-en.png)](docs/screenshots/monitor-en.png)

## Documentation

- [Usage, commands, presets and recovery](docs/guide.en.md)
- [Portable installation](docs/portable.en.md) · [Building and testing](docs/build.en.md)
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security reports](SECURITY.md)

The entire project is licensed under the [GNU General Public License version 2](LICENSE) (GPL-2.0-only).
