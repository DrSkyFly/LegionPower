# Legion Power 0.7.0 portable edition

The portable archive includes the Python application, the compatibility tool, the license and the installation notes. Use the [full source tree](https://github.com/DrSkyFly/LegionPower/tree/v0.7.0) to build system packages.

## Check compatibility

Extract the archive and run these commands as a regular user. The CLI needs system Python 3.10 or later. No GTK libraries are required for text output.

```sh
tar -xf legion-power-0.7.0.tar.xz
cd legion-power-0.7.0
LEGION_POWER_LANG=en ./tools/check-compat
./legion-power --lang en status
./legion-power --lang en monitor
```

Run `./legion-power` to open the GUI. It requires PyGObject, GTK 4.14+ and libadwaita 1.5+ with introspection data. The language menu offers English, Russian and the system setting.

Profiles and limits depend on the laptop, BIOS and running kernel. Use `./legion-power demo intel-10` to explore a simulated configuration without hardware access.

## Install for write access

Download the package for your system and `SHA256SUMS` from the [release](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.7.0). Run `sha256sum --check --ignore-missing SHA256SUMS` in the download folder and confirm the filename and `OK` result. These are standalone packages with no repository subscription.

| System | Installation |
|---|---|
| Ubuntu, Mint, Debian | `sudo apt install ./legion-power_0.7.0_all.deb` |
| Fedora | `sudo dnf install ./legion-power-0.7.0-1.noarch.rpm` |
| Arch Linux | `sudo pacman -U ./legion-power-0.7.0-1-any.pkg.tar.zst` |

For extra controls on AMD and Intel Legion Gen 8–10 laptops, download the companion DKMS 0.5.0 package for your distribution. It needs Linux 6.17–7.x on x86-64, matching kernel headers and compatible Lenovo WMI tables. See the [installation guide](https://github.com/DrSkyFly/LegionPower/blob/v0.7.0/docs/guide.en.md#install-dkms). Run `legion-power` as a regular user.
