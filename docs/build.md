# Самостоятельная сборка Legion Power

[English](build.en.md) · [На главную](../README.md) · [Установка готовых пакетов](compatibility.md)

Для сборки не нужен ноутбук Lenovo. Скрипты запускайте от обычного пользователя в полном дереве исходников. Переносимый архив содержит только файлы, необходимые для запуска приложения.

## Исходники релиза

```sh
git clone --branch v0.6.1 --depth 1 https://github.com/DrSkyFly/LegionPower.git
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

Скрипт собирает два файла. Для обычной установки или обновления нужен `dist/legion-power_0.6.1_all.deb`.

```sh
sudo apt install ./dist/legion-power_0.6.1_all.deb
legion-power status
```

Второй пакет содержит исходники модуля DKMS 0.4.0 только для 82WM с BIOS LPCN62WW и ядром 7.0.x. DKMS компилирует модуль при установке. Сборка DEB не устанавливает и не загружает его. [Инструкция для 82WM](compatibility.md#особый-случай-82wm)

## Fedora

```sh
sudo dnf install git bash coreutils tar xz desktop-file-utils rpm-build
./tools/build-linux --rpm
(cd dist/linux && sha256sum --check SHA256SUMS)
sudo dnf install ./dist/linux/legion-power-0.6.1-1.noarch.rpm
```

## Arch Linux

```sh
sudo pacman -S --needed base-devel git desktop-file-utils libarchive xz zstd
./tools/build-linux --arch
(cd dist/linux && sha256sum --check SHA256SUMS)
sudo pacman -U ./dist/linux/legion-power-0.6.1-1-any.pkg.tar.zst
```

Сборка выполняется через `makepkg`. Зависимости приложения устанавливаются менеджером пакетов при установке готового файла.

## Переносимый архив

Понадобятся Bash, GNU tar, coreutils, xz и `desktop-file-validate` из desktop-file-utils. Команда `./tools/build-linux` создаёт `dist/linux/legion-power-0.6.1.tar.xz`. Варианты с `--rpm` и `--arch` также создают архив.

Для просмотра прямо из исходников достаточно `./legion-power --lang ru status` или `./legion-power demo amd-8`. Для записи на ноутбук требуется установленный системный обработчик.

## Проверки и выпуск

- `/usr/bin/python3 -m unittest -v` проверяет расчёты, отчёты, локализацию, авторизацию и операции на временных файлах.
- `./tests/check-driver` проверяет код модуля с имитацией ядра и WMI под AddressSanitizer и UndefinedBehaviorSanitizer.
- `./tests/check-ui` запускает GTK под Xvfb. Запись проверяется на имитаторе. Реальные датчики и параметры открываются только для чтения. Тестовые снимки остаются в `build/ui/`.
- `./tests/check-firmware` требует локальную таблицу DSDT поддерживаемой модели и ACPICA. Эта дополнительная проверка не входит в обычную сборку. Не публикуйте таблицы прошивки.
- `./tools/build-release` собирает все форматы на одном компьютере с инструментами DEB, RPM и Arch. Для сверки дополнительно нужны `rpmkeys`, `rpm2cpio`, `cpio` и `bsdtar`. Скрипт проверяет файлы через `./tests/check-packages` и помещает пять пакетов и общий список SHA256SUMS в `dist/release/`. Перед публикацией проверьте список файлов, версию и контрольные суммы.

`legion-power probe`, `tools/check-gpu` и запуск `tools/install-and-check` без параметров выполняют аппаратные проверки с записью. Не используйте их для обычной сборки или проверки совместимости.

Для отдельной проверки на совместимом 82WM после обновления есть `./tools/check-fans`. Эта команда **включает максимум на шесть секунд** и возвращает автоматику через тот же системный обработчик. Во время проверки оставьте питание от сети и Custom. Запускайте только если согласны на эту запись. Локальный отчёт остаётся в `.local/`.
