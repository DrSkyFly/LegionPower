# Legion Power

[English](README.en.md) · **Русский** · [Скачать 0.8.0](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.8.0) · [Руководство](docs/guide.md) · [Сборка](docs/build.md)

[![Проверки](https://github.com/DrSkyFly/LegionPower/actions/workflows/check.yml/badge.svg)](https://github.com/DrSkyFly/LegionPower/actions/workflows/check.yml)

**Профили питания и мониторинг Lenovo Legion в Linux.** Переключайте режимы одним нажатием, задавайте мощность CPU и GPU в Custom и следите за температурами, частотами и оборотами вентиляторов. Для этого можно использовать окно GTK или терминал.

| Настройка Custom | Потребление за последнюю минуту |
|:---:|:---:|
| [![Настройки мощности и температуры](docs/screenshots/custom-ru.png)](docs/screenshots/custom-ru.png) | [![График мощности CPU и GPU](docs/screenshots/watts-ru.png)](docs/screenshots/watts-ru.png) |

Снимки сделаны на Legion R9000P ARX8 с Ryzen 9 7945HX и GeForce RTX 4060. Нажмите на изображение, чтобы открыть его в полном размере. Параметры на снимках относятся к этому ноутбуку.

**В версии 0.8.0** можно [сохранить несколько пресетов Custom](docs/guide.md#мои-пресеты) и переключаться между ними одним нажатием. Для перехода с 0.7.x достаточно обновить приложение. Модуль DKMS остаётся на версии 0.5.0.

**Модуль DKMS 0.5.0** подходит для проверки Legion Gen 8–10 на AMD и Intel. Он использует логику [драйвера Linux 7.2](https://github.com/torvalds/linux/blob/v7.2/drivers/platform/x86/lenovo/wmi-other.c#L1326-L1377) и определяет доступные лимиты, шаги и температурные пороги по таблицам BIOS. Список настроек у каждого ноутбука свой.

## Установка

Выберите строку своей системы. Для начала можно установить только приложение. Если штатных функций ядра недостаточно, скачайте также модуль DKMS из той же строки. Оба файла устанавливаются [по инструкции для вашей системы](docs/compatibility.md#установка-dkms).

| Система | Приложение 0.8.0 | Модуль DKMS 0.5.0 |
|---|---|---|
| Ubuntu, Mint, Debian | [Приложение DEB](https://github.com/DrSkyFly/LegionPower/releases/download/v0.8.0/legion-power_0.8.0_all.deb) | [Модуль DEB](https://github.com/DrSkyFly/LegionPower/releases/download/v0.8.0/legion-power-extra-dkms_0.5.0_all.deb) |
| Fedora | [Приложение RPM](https://github.com/DrSkyFly/LegionPower/releases/download/v0.8.0/legion-power-0.8.0-1.noarch.rpm) | [Модуль RPM](https://github.com/DrSkyFly/LegionPower/releases/download/v0.8.0/legion-power-extra-dkms-0.5.0-1.noarch.rpm) |
| Arch Linux | [Приложение pacman](https://github.com/DrSkyFly/LegionPower/releases/download/v0.8.0/legion-power-0.8.0-1-any.pkg.tar.zst) | [Модуль pacman](https://github.com/DrSkyFly/LegionPower/releases/download/v0.8.0/legion-power-extra-dkms-0.5.0-1-any.pkg.tar.zst) |
| Без установки | [Архив с диагностикой](https://github.com/DrSkyFly/LegionPower/releases/download/v0.8.0/legion-power-0.8.0.tar.xz) | — |

Проверьте загруженный файл по [SHA256SUMS](https://github.com/DrSkyFly/LegionPower/releases/download/v0.8.0/SHA256SUMS). Если скачаны только нужные пакеты и список сумм, выполните `sha256sum --check --ignore-missing SHA256SUMS`. Убедитесь, что напротив выбранного файла есть отметка `OK`.

После установки откройте **Legion Power** через меню приложений или запустите `legion-power` от обычного пользователя. В верхнем левом углу можно выбрать **Русский**, **English** или язык системы.

> Для DKMS нужны Linux 6.17–7.x на x86-64, заголовки вашего ядра и совместимая прошивка Lenovo WMI. После установки нажмите **Подключить** или выполните `legion-power driver`. Модуль загружается по запросу и дополняет штатные драйверы. **Максимальные обороты** доступны только на 82WM с BIOS LPCN62WW и ядром 7.0.x.

## Что поддерживает мой ноутбук

Из распакованного архива можно проверить доступные функции без прав администратора и без записи в прошивку.

```sh
tar -xf legion-power-0.8.0.tar.xz
cd legion-power-0.8.0
./tools/check-compat
./legion-power status
./legion-power monitor
```

Приложение находит профили GameZone и параметры Other Mode по интерфейсам ядра. Список зависит от BIOS, ядра, текущего профиля и питания. Установка графических библиотек сама по себе не добавляет аппаратных функций.

- На **82WM / LPCN62WW** в Ubuntu 26.04 проверены показания, изменение лимитов и управление вентиляторами в предыдущих версиях. Новая версия модуля прошла [тесты на реальных ядрах в QEMU](docs/verification.md) с имитацией прошивки.
- Наборы параметров **Gen 8–10 на AMD и Intel** дополнительно проверены на имитаторах. Поддержку конкретной прошивки можно уточнить по [таблице совместимости](docs/compatibility.md).
- Для окна нужны Python 3.10+, PyGObject, GTK 4.14+ и libadwaita 1.5+. Для записи настроек установите системный пакет. Проект не связан с Lenovo.

## Первый запуск

1. На вкладке **Питание** выберите профиль. Он включится сразу. Перед выходом из Custom можно сохранить текущие лимиты через **Сохранить** или `Ctrl+S`.
2. Для настройки **Custom** подключите блок питания. Ручные правки и значения из BIOS запишите кнопкой **Применить**. Для быстрого переключения нажмите на название в строке **Мои пресеты**.
3. Откройте **Мониторинг** клавишами `Alt+2`. Выберите график. Вкладка показывает только доступные датчики, включая корректные нулевые значения. Для возврата нажмите `Alt+1`.

[![Температуры и обороты на реальном Legion](docs/screenshots/monitor-ru.png)](docs/screenshots/monitor-ru.png)

## Документация

- [Команды, сохранение настроек и восстановление](docs/guide.md)
- [Установка, совместимость и версии ядра](docs/compatibility.md)
- [Сборка из исходников и тестирование](docs/build.md) · [Что проверено](docs/verification.md)
- [Изменения](CHANGELOG.md) · [Помощь проекту](CONTRIBUTING.md) · [Сообщить об уязвимости](SECURITY.md)

Весь проект распространяется на условиях [GNU GPL версии 2](LICENSE) (GPL-2.0-only).
