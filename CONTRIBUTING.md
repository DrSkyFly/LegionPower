# Участие в проекте · Contributing

## Русский

Для сообщения об ошибке или совместимости используйте [шаблоны задач](https://github.com/DrSkyFly/LegionPower/issues/new/choose). Укажите версию приложения, код модели, BIOS, версию ядра, профиль и источник питания. Включайте только необходимые данные. Уберите имена, адреса, пути из домашнего каталога, серийные номера и UUID. Не прикладывайте дампы ACPI, резервные копии или ключи.

Без прав администратора выполните `./tools/check-compat` из исходников или архива. Для проверки конкретного отчёта сохраните его локально и откройте в отдельном окне.

```sh
./legion-power report > legion-report.json
./legion-power demo --report legion-report.json
```

В изменениях для новых моделей опирайтесь на обнаруженные параметры драйвера. Не переносите диапазоны и адреса с другого ноутбука. Приложите тест на имитаторе и опишите, что проверено на реальном устройстве. Проверьте [сборку](docs/build.md) и оба языка. Скриншоты для документации делайте в тёмной теме на реальном ноутбуке, отдельно на русском и английском.

## English

Use the [issue forms](https://github.com/DrSkyFly/LegionPower/issues/new/choose) for bugs and compatibility reports. Include the app version, machine type, BIOS, kernel version, profile and power source. Share only relevant information. Remove names, addresses, home paths, serial numbers and UUIDs. Keep ACPI dumps, backups and keys private.

Run `LEGION_POWER_LANG=en ./tools/check-compat` without sudo from the source tree or the portable archive. The commands above save a report locally and replay it in a separate window.

For new hardware support, discover settings from the driver. Avoid carrying over ranges or addresses from another laptop. Add a test with a mock controller and describe any real hardware checks. Follow the [build instructions](docs/build.en.md) and check both languages. Documentation screenshots should show a real laptop in dark mode, with separate Russian and English captures.

See [SECURITY.md](SECURITY.md) for private reporting. Contributions use [GPL-2.0-only](LICENSE).
