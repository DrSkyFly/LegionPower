# Legion Power

**English** · [Русский](README.md) · [Download 0.6.0](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.6.0) · [User guide](docs/guide.en.md) · [Build from source](docs/build.en.md)

[![Checks](https://github.com/DrSkyFly/LegionPower/actions/workflows/check.yml/badge.svg)](https://github.com/DrSkyFly/LegionPower/actions/workflows/check.yml)

**Power profiles and live monitoring for Lenovo Legion laptops on Linux.** Switch profiles with one click, set CPU and GPU power limits in Custom, and track temperatures, clock speeds and fan speeds from a GTK window or the terminal.

| Custom limits | Power draw over the last minute |
|:---:|:---:|
| [![CPU and GPU power limits and thermal thresholds](docs/screenshots/custom-en.png)](docs/screenshots/custom-en.png) | [![Live CPU and GPU power graph](docs/screenshots/watts-en.png)](docs/screenshots/watts-en.png) |

These screenshots show a Legion R9000P ARX8 with a Ryzen 9 7945HX and GeForce RTX 4060. Click either image for the full size. The settings shown are specific to that machine.

**New in 0.6.0** · Build a Custom draft from a factory profile with **Start from → Copy**. A separate button switches fans to full speed or back to automatic control immediately. The CPU panel shows CCD1 and CCD2 temperatures when available.

## Install

Download **one** application package from the [release page](https://github.com/DrSkyFly/LegionPower/releases/latest). Open a terminal in your download directory.

| Distribution | Download | Command |
|---|---|---|
| Ubuntu, Mint, Debian | [DEB](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.0/legion-power_0.6.0_all.deb) | `sudo apt install ./legion-power_0.6.0_all.deb` |
| Fedora | [RPM](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.0/legion-power-0.6.0-1.noarch.rpm) | `sudo dnf install ./legion-power-0.6.0-1.noarch.rpm` |
| Arch Linux | [pacman package](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.0/legion-power-0.6.0-1-any.pkg.tar.zst) | `sudo pacman -U ./legion-power-0.6.0-1-any.pkg.tar.zst` |
| Portable | [Archive](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.0/legion-power-0.6.0.tar.xz) | `tar -xf legion-power-0.6.0.tar.xz` |

Download [SHA256SUMS](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.0/SHA256SUMS) alongside your package. Run `sha256sum --check --ignore-missing SHA256SUMS` and check that the chosen file is listed as `OK`.

After installation, run `legion-power` as a regular user or launch **Legion Power** from your application menu. Select **English**, **Русский** or the system language in the upper left corner.

> The optional **legion-power-extra-dkms 0.4.0** package is exclusively for **82WM with BIOS LPCN62WW and Linux 7.0.x**. Install only the application on other laptops. [Check compatibility before installing the module](docs/guide.en.md#optional-module-for-82wm)

## Check your laptop

The portable archive lets you inspect the available controls without administrator access or firmware writes.

```sh
cd legion-power-0.6.0
./tools/check-compat
./legion-power status
./legion-power monitor
```

Legion Power discovers GameZone profiles and Other Mode controls through Linux kernel interfaces. Availability depends on your BIOS, kernel, profile and power source.

- Real sensor data and Custom limit changes were tested on **82WM / LPCN62WW** running Ubuntu 26.04.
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
