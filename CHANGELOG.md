# Изменения · Changelog

## [0.8.0](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.8.0)

- В Custom можно сохранять несколько пресетов через **Сохранить** или `Ctrl+S`. Нажатие на имя сразу применяет лимиты. Стрелка рядом открывает редактор и команды обновления, переименования и удаления.
- Перед переключением приложение предлагает сохранить правки. Ручные изменения и копирование из BIOS по-прежнему требуют **Применить**. Добавлены команды `preset list`, `preset save` и `preset apply` с поддержкой `--dry-run` при применении. Модуль DKMS остаётся на версии 0.5.0.
- Save multiple Custom presets with **Save** or `Ctrl+S`. Click a name to apply its limits immediately. The arrow opens a menu to preview, update, rename or delete the preset.
- The app offers to save pending edits before switching. Manual changes and values copied from the BIOS still require **Apply**. The CLI adds `preset list`, `preset save` and `preset apply`, with `--dry-run` for the apply command. The DKMS module stays at 0.5.0.

## [0.7.1](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.7.1)

- В Custom связанные лимиты CPU теперь подстраиваются при перемещении ползунка или вводе числа. При повышении длительного лимита растут только те ступени, которые оказались ниже него. При снижении пикового лимита действует обратное правило. Запись по-прежнему требует нажатия «Применить».
- Для перехода с 0.7.0 достаточно обновить приложение. Модуль DKMS 0.5.0 остаётся прежним.
- Custom now adjusts linked CPU limits as you move a slider or enter a value. Raising the sustained limit lifts only the stages below it. Lowering the peak limit brings down any stages above it. Changes still require **Apply**.
- To upgrade from 0.7.0, update the app only. The DKMS module stays at 0.5.0.

## [0.7.0](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.7.0)

- Модуль DKMS 0.5.0 для Legion Gen 8–10 на AMD и Intel определяет по таблицам прошивки до 18 параметров, штатные значения профилей и до четырёх тахометров. Логика распознавания перенесена из Linux 7.2. Для Ubuntu, Fedora и Arch Linux доступны отдельные пакеты приложения и модуля.
- Распознаются оба варианта имён WMI. Приложение сверяет шаги и доступ на запись с прошивкой. Исправлена обработка пустых ячеек CPU в Linux 6.x. Максимальные обороты по-прежнему доступны только на 82WM с LPCN62WW и Linux 7.0.x. [Установка](docs/compatibility.md#установка-dkms) · [Что проверено](docs/verification.md)
- DKMS 0.5.0 adapts Linux 7.2 discovery for AMD and Intel Legion Gen 8–10 laptops. Firmware supplies up to 18 settings, factory profile defaults and up to four tachometers. Ubuntu, Fedora and Arch Linux each get an application package and a matching optional DKMS package.
- Both WMI naming schemes are supported. The app checks increments and write permissions against firmware and handles empty CPU slots on Linux 6.x. Full fan speed still requires 82WM with LPCN62WW and Linux 7.0.x. [Install](docs/guide.en.md#install-dkms) · [Verification](docs/verification.md)

## [0.6.1](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.6.1)

- После первого открытия «Мониторинга» датчики продолжают опрашиваться на вкладке «Питание». Смена вкладки больше не создаёт разрывов на графике. Скрытый график обновляется при возврате. Ручная пауза сохраняется.
- After you first open Monitoring, sensor sampling continues on the Power tab. Switching tabs no longer leaves gaps in the graph. The graph redraws on return and a manual pause stays in effect.

## [0.6.0](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.6.0)

- В Custom доступно копирование штатных настроек BIOS в черновик без смены профиля. Запись только по кнопке «Применить».
- Для 82WM с LPCN62WW и ядром 7.0.x добавлен отдельный переключатель максимальных оборотов и автоматики. Нужен модуль 0.4.0.
- Температуры CCD1 и CCD2 перенесены в блок CPU. Уточнено, как порог мощности CPU влияет на регулировку GPU при питании от сети.

- Copy a BIOS profile into a Custom draft without switching profiles. Click Apply to write the changes.
- Switch both fans between automatic control and full speed independently of the draft. Requires module 0.4.0 on 82WM with LPCN62WW and Linux 7.0.x.
- See available CCD1 and CCD2 temperatures in the CPU panel. The TPP tooltip now explains when the system adjusts GPU power on AC.

## [0.5.0](https://github.com/DrSkyFly/LegionPower/releases/tag/v0.5.0)

Первый публичный выпуск. Содержит приложение 0.5.0 и отдельный модуль 0.3.0 для 82WM с BIOS LPCN62WW и ядром 7.0.x.

- Добавлены русский и английский языки с переключением в открытом окне и выбором языка для одного запуска через `--lang`.
- Черновики Custom и история графиков сохраняются при смене языка.
- Переведены интерфейс, терминал, сообщения проверки параметров и утилита совместимости.
- Добавлены два руководства, реальные снимки в тёмной теме, сборка для DEB, RPM и Arch, переносимый архив и контрольные суммы.

First public release. Includes application 0.5.0 and optional module 0.3.0 for 82WM with LPCN62WW and Linux 7.0.x.

- Switch between English and Russian in the window or use `--lang` for one launch.
- Keep Custom drafts and graph history when switching languages.
- Localized the GUI, CLI, validation messages and compatibility tool.
- Added bilingual guides, real dark-theme screenshots, DEB, RPM, Arch, portable builds and checksums.

## До первого публичного релиза · Earlier local builds

| Версия / Version | Изменение | Change |
|---|---|---|
| 0.4.1 | Скрытие отсутствующих датчиков и пустых графиков | Hide missing sensors and empty graphs |
| 0.4.0 | Живой мониторинг, история за минуту, тахометры в DKMS 0.3.0 | Live monitoring, one minute of history and tachometers in DKMS 0.3.0 |
| 0.3.0 | Мгновенная смена профиля, температура, просмотр штатных лимитов, sudo и Polkit | Immediate profile switching, thermal thresholds, preset limits, sudo and Polkit |
| 0.2.0 | Определение возможностей Gen 8–10, автономные примеры AMD и Intel | Capability discovery for Gen 8–10 and offline AMD and Intel examples |
| 0.1.x | Профили, лимиты Custom, сохранение и восстановление | Profiles, Custom limits, backup and restore |
