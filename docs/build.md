# Самостоятельная сборка Legion Power

[English](build.en.md) · [На главную](../README.md) · [Установка готовых пакетов](compatibility.md)

Для сборки не нужен ноутбук Lenovo. Скрипты запускайте от обычного пользователя в полном дереве исходников. Переносимый архив содержит только файлы, необходимые для запуска приложения.

## Исходники релиза

```sh
git clone --branch v0.7.1 --depth 1 https://github.com/DrSkyFly/LegionPower.git
cd LegionPower
```

Для текущей версии разработки клонируйте ветку `main`. Команды ниже рассчитаны на Bash. Окно использует системный Python 3.10+, PyGObject, GTK 4.14+ и libadwaita 1.5+. Терминал работает без GTK.

## Ubuntu, Mint и Debian

Для сборки DEB, запуска приложения и тестов на Ubuntu 24.04 или новее установите зависимости.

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

Скрипт собирает два файла. Для обычной установки или обновления нужен `dist/legion-power_0.7.1_all.deb`.

```sh
sudo apt install ./dist/legion-power_0.7.1_all.deb
legion-power status
```

Второй пакет `legion-power-extra-dkms_0.5.0_all.deb` содержит исходники модуля для Legion Gen 8–10. DKMS компилирует модуль на целевой машине при установке. Сборка пакета не загружает его в ядро. [Установка приложения и DKMS для всех трёх систем](compatibility.md#установка-dkms)

## Fedora

Скрипт создаёт два RPM в `dist/linux/`. Для установки обоих пакетов понадобятся `dkms` и `kernel-devel` для нужного ядра.

```sh
sudo dnf install git bash coreutils tar xz desktop-file-utils rpm-build
./tools/build-linux --rpm
(cd dist/linux && sha256sum --check SHA256SUMS)
sudo dnf install ./dist/linux/legion-power-0.7.1-1.noarch.rpm
```

## Arch Linux

В `dist/linux/` появятся два пакета pacman. Сборку модуля при установке запускают [хуки пакета dkms](https://archlinux.org/packages/extra/any/dkms/files/).

```sh
sudo pacman -S --needed base-devel git desktop-file-utils libarchive xz zstd
./tools/build-linux --arch
(cd dist/linux && sha256sum --check SHA256SUMS)
sudo pacman -U ./dist/linux/legion-power-0.7.1-1-any.pkg.tar.zst
```

Сборка выполняется через `makepkg`. Зависимости приложения устанавливаются менеджером пакетов при установке готового файла.

## Переносимый архив

Понадобятся Bash, GNU tar, coreutils, xz и `desktop-file-validate` из desktop-file-utils. Команда `./tools/build-linux` создаёт `dist/linux/legion-power-0.7.1.tar.xz`. Варианты с `--rpm` и `--arch` также создают архив.

Для просмотра прямо из исходников достаточно `./legion-power --lang ru status` или `./legion-power demo amd-8`. Для записи на ноутбук требуется установленный системный обработчик.

## Проверки и выпуск

- `/usr/bin/python3 -m unittest -v` проверяет расчёты, отчёты, локализацию, авторизацию и операции на временных файлах.
- `./tests/check-driver` проверяет код модуля с имитацией ядра и WMI под AddressSanitizer и UndefinedBehaviorSanitizer.
- `./tests/check-vm` загружает гостевое ядро и модуль в QEMU без дисков и сети. Вымышленные DMI и ACPI воспроизводят операции с лимитами. Параметр `--app-root` подключает файлы распакованных приложения и DKMS. [Пример запуска](verification.md#qemu)
- `./tests/check-ui` запускает GTK под Xvfb. Запись проверяется на имитаторе. Реальные датчики и параметры открываются только для чтения. Тестовые снимки остаются в `build/ui/`.
- `./tests/check-firmware` требует локальную таблицу DSDT поддерживаемой модели и ACPICA. Эта дополнительная проверка не входит в обычную сборку. Не публикуйте таблицы прошивки.
- `./tools/build-release` собирает все форматы на одном компьютере с инструментами DEB, RPM и Arch. Для сверки дополнительно нужны `rpmkeys`, `rpm2cpio`, `cpio` и `bsdtar`. Скрипт проверяет файлы через `./tests/check-packages` и помещает три пары пакетов, переносимый архив и общий список SHA256SUMS в `dist/release/`. Перед публикацией проверьте список файлов, версию и контрольные суммы.

`legion-power probe`, `tools/check-gpu` и запуск `tools/install-and-check` без параметров выполняют аппаратные проверки с записью. Не используйте их для обычной сборки или проверки совместимости.

Для отдельной проверки на совместимом 82WM после обновления есть `./tools/check-fans`. Эта команда **включает максимум на шесть секунд** и возвращает автоматику через тот же системный обработчик. Во время проверки оставьте питание от сети и Custom. Запускайте только если согласны на эту запись. Локальный отчёт остаётся в `.local/`.
