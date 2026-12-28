# Legion Power

[English](README.en.md) · **Русский** · [Скачать 0.6.1](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.6.1) · [Руководство](docs/guide.md) · [Сборка](docs/build.md)

[![Проверки](https://github.com/DrSkyFly/LegionPower/actions/workflows/check.yml/badge.svg)](https://github.com/DrSkyFly/LegionPower/actions/workflows/check.yml)

**Профили питания и мониторинг Lenovo Legion в Linux.** Переключайте режимы одним нажатием, задавайте мощность CPU и GPU в Custom и следите за температурами, частотами и оборотами вентиляторов. Для этого можно использовать окно GTK или терминал.

| Настройка Custom | Потребление за последнюю минуту |
|:---:|:---:|
| [![Настройки мощности и температуры](docs/screenshots/custom-ru.png)](docs/screenshots/custom-ru.png) | [![График мощности CPU и GPU](docs/screenshots/watts-ru.png)](docs/screenshots/watts-ru.png) |

Снимки сделаны на Legion R9000P ARX8 с Ryzen 9 7945HX и GeForce RTX 4060. Нажмите на изображение, чтобы открыть его в полном размере. Параметры на снимках относятся к этому ноутбуку.

**В версии 0.6.1** можно открыть «Мониторинг», перейти на вкладку «Питание» и затем посмотреть на графике, как изменились показатели за последнюю минуту. Пока график скрыт, приложение продолжает собирать данные без перерисовки. Для обновления с 0.6.0 достаточно установить новый пакет приложения.

## Установка

Скачайте **один** файл для своей системы из [релиза](https://github.com/DrSkyFly/LegionPower/releases/latest). Откройте терминал в каталоге загрузки.

| Система | Пакет | Команда |
|---|---|---|
| Ubuntu, Mint, Debian | [DEB](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.1/legion-power_0.6.1_all.deb) | `sudo apt install ./legion-power_0.6.1_all.deb` |
| Fedora | [RPM](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.1/legion-power-0.6.1-1.noarch.rpm) | `sudo dnf install ./legion-power-0.6.1-1.noarch.rpm` |
| Arch Linux | [Пакет pacman](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.1/legion-power-0.6.1-1-any.pkg.tar.zst) | `sudo pacman -U ./legion-power-0.6.1-1-any.pkg.tar.zst` |
| Без установки | [Архив](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.1/legion-power-0.6.1.tar.xz) | `tar -xf legion-power-0.6.1.tar.xz` |

Проверьте загруженный файл по [SHA256SUMS](https://github.com/DrSkyFly/LegionPower/releases/download/v0.6.1/SHA256SUMS). Если скачаны только нужные пакеты и список сумм, выполните `sha256sum --check --ignore-missing SHA256SUMS`. Убедитесь, что напротив выбранного файла есть отметка `OK`.

После установки откройте **Legion Power** через меню приложений или запустите `legion-power` от обычного пользователя. В верхнем левом углу можно выбрать **Русский**, **English** или язык системы.

> Дополнительный модуль **legion-power-extra-dkms 0.4.0** предназначен только для **82WM с BIOS LPCN62WW и ядром 7.0.x**. Для остальных моделей установите только приложение. [Проверка модели и установка модуля](docs/compatibility.md#особый-случай-82wm)

## Что поддерживает мой ноутбук

Из распакованного архива можно проверить доступные функции без прав администратора и без записи в прошивку.

```sh
cd legion-power-0.6.1
./tools/check-compat
./legion-power status
./legion-power monitor
```

Приложение находит профили GameZone и параметры Other Mode по интерфейсам ядра. Список зависит от BIOS, ядра, текущего профиля и питания. Установка графических библиотек сама по себе не добавляет аппаратных функций.

- На **82WM / LPCN62WW** проверены реальные показания и управление лимитами в Ubuntu 26.04.
- Наборы параметров **Gen 8–10 на AMD и Intel** дополнительно проверены на имитаторах. Поддержку конкретной прошивки можно уточнить по [таблице совместимости](docs/compatibility.md).
- Для окна нужны Python 3.10+, PyGObject, GTK 4.14+ и libadwaita 1.5+. Для записи настроек установите системный пакет. Проект не связан с Lenovo.

## Первый запуск

1. Вкладка **Питание** показывает доступные профили. Выбор профиля действует сразу. Если вы уже настроили Custom, сохраните набор через меню или `Ctrl+S` перед переключением.
2. Для изменения лимитов подключите блок питания и выберите **Custom**. Отредактируйте значения, проверьте их и нажмите **Применить**.
3. Откройте **Мониторинг** клавишами `Alt+2`. Выберите график. Вкладка показывает только доступные датчики, включая корректные нулевые значения. Для возврата нажмите `Alt+1`.

[![Температуры и обороты на реальном Legion](docs/screenshots/monitor-ru.png)](docs/screenshots/monitor-ru.png)

## Документация

- [Команды, сохранение настроек и восстановление](docs/guide.md)
- [Установка, совместимость и версии ядра](docs/compatibility.md)
- [Сборка из исходников и тестирование](docs/build.md) · [Что проверено](docs/verification.md)
- [Изменения](CHANGELOG.md) · [Помощь проекту](CONTRIBUTING.md) · [Сообщить об уязвимости](SECURITY.md)

Весь проект распространяется на условиях [GNU GPL версии 2](LICENSE) (GPL-2.0-only).
