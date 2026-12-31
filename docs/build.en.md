# Build Legion Power from source

[Русский](build.md) · [Home](../README.en.md) · [User guide](guide.en.md)

Use the full source tree and run the build scripts as a regular user. A Lenovo laptop is not required. The portable archive only contains the files needed to run the application.

## Get the release sources

```sh
git clone --branch v0.8.0 --depth 1 https://github.com/DrSkyFly/LegionPower.git
cd LegionPower
```

Use the `main` branch to work on the development version. The scripts use Bash. The GUI uses the system Python 3.10+, PyGObject, GTK 4.14+ and libadwaita 1.5+. The CLI works without GTK.

## Debian, Ubuntu and Mint

For the DEB build, GUI and tests on Ubuntu 24.04 or later, install the following dependencies.

```sh
sudo apt update
sudo apt install git python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 pkexec kmod \
  dpkg-dev desktop-file-utils xz-utils build-essential xvfb xauth imagemagick
/usr/bin/python3 -m unittest -v
./tests/check-driver
./tests/check-ui
./tools/build-debs
(cd dist && sha256sum --check SHA256SUMS)
```

Install or upgrade the application with the following commands.

```sh
sudo apt install ./dist/legion-power_0.8.0_all.deb
legion-power status
```

The second package, `legion-power-extra-dkms_0.5.0_all.deb`, includes the companion source for Legion Gen 8–10. DKMS compiles it on installation. Building packages leaves the running kernel untouched. [Install the app and DKMS on all three distributions](guide.en.md#install-dkms)

## Fedora

The script creates two RPMs in `dist/linux/`. To install both, use `dkms` and `kernel-devel` for the target kernel.

```sh
sudo dnf install git bash coreutils tar xz desktop-file-utils rpm-build
./tools/build-linux --rpm
(cd dist/linux && sha256sum --check SHA256SUMS)
sudo dnf install ./dist/linux/legion-power-0.8.0-1.noarch.rpm
```

## Arch Linux

The script produces two pacman packages in `dist/linux/`. The [hooks shipped by dkms](https://archlinux.org/packages/extra/any/dkms/files/) build the module at installation.

```sh
sudo pacman -S --needed base-devel git desktop-file-utils libarchive xz zstd
./tools/build-linux --arch
(cd dist/linux && sha256sum --check SHA256SUMS)
sudo pacman -U ./dist/linux/legion-power-0.8.0-1-any.pkg.tar.zst
```

The build uses `makepkg`. The distribution package manager resolves the application dependencies during installation.

## Portable build

Install Bash, GNU tar, coreutils, xz and `desktop-file-validate` from desktop-file-utils. Run `./tools/build-linux` to produce `dist/linux/legion-power-0.8.0.tar.xz`. The `--rpm` and `--arch` builds also produce this archive.

To run from the source directory, try `./legion-power --lang en status` or `./legion-power demo amd-8`. Hardware writes require the installed system helper.

## Checks and release packaging

- `/usr/bin/python3 -m unittest -v` covers validation, reports, both languages, authorization and operations on mock hardware.
- `./tests/check-driver` runs the kernel module logic with mock WMI calls under AddressSanitizer and UndefinedBehaviorSanitizer.
- `./tests/check-vm` runs a diskless, offline QEMU guest with synthetic ACPI tables and DMI. Add `--app-root` to test extracted application and DKMS packages. [Example invocation](verification.md#qemu)
- `./tests/check-ui` runs GTK on Xvfb. It exercises writes against a test controller. The real system is accessed only for reading. Test screenshots stay under `build/ui/`.
- `./tests/check-firmware` is optional and requires a local DSDT from a compatible laptop and ACPICA. Keep firmware tables private.
- `./tools/build-release` builds all formats on one host with DEB, RPM and Arch tooling. Verification also requires `rpmkeys`, `rpm2cpio`, `cpio` and `bsdtar`. The script runs `./tests/check-packages` and collects three package pairs, a portable archive and SHA256SUMS in `dist/release/`. Check the version, filenames and hashes before publishing.

The hardware tests `legion-power probe`, `tools/check-gpu` and `tools/install-and-check` without arguments can write real power limits. They are outside the build and compatibility checks.

On the supported 82WM, the optional `./tools/check-fans` test **sets both fans to full speed for six seconds**, then restores automatic control in the same helper process. Keep AC connected and Custom active during the test. Only run it if you intend to change the fan mode. Its local log stays under `.local/`.
