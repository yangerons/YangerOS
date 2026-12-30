# YangerOS (E:\nado\MyOS) — Карта проекта для Codex

## Жёсткие правила экономии токенов
- НЕ сканируй `cache/`, `tools/`, `*.iso`, `*.qcow2`, `*.deb` и гигантские логи (читай только последние 20 строк).
- Окончания строк: `.sh`, `.py`, `.rs`, `.desktop`, `.xml`, `.rasi`, `tint2rc` — строго **LF**; `.bat` — **CRLF UTF-8 без BOM**.
- Кэш `E:\nado\MyOS\cache\builder.qcow2` НЕ удалять. Долгие сборки не запускать внутри терминала агента.
- Если задача объёмная, можно поручить независимые части работы двум субагентам.
- После исправлений всегда фиксировать изменения и выполнять `git push`.

## Ключевые файлы и папки
- `build\build.sh` — главный скрипт сборки внутри VM (пакеты, конфиги, компиляция Rust-приложений, `lb config` с `zstd`).
- `start_build_bg.bat` / `watch_build.bat` / `test_os.bat` — запуск сборки в фоне, мониторинг и тест ISO в QEMU.
- `build\config\includes.chroot\opt\yanger-browser\` — браузер на Rust + GTK3/WebKit2GTK.
- `build\config\includes.chroot\opt\yanger-steam\` — лёгкий игровой клиент-оболочка Steam на Rust + GTK3.
- `build\config\includes.chroot\opt\yanger-files\` — файловый менеджер на Rust + GTK3.
- `build\config\includes.chroot\usr\local\bin\yanger-settings.py` — Центр настроек (стиль Win10).
- `build\config\includes.chroot\usr\local\bin\yanger-taskmgr.py` — Диспетчер задач.
- `build\config\includes.chroot\etc\skel\.config\openbox\rc.xml` — горячие клавиши (`Super_L` -> Rofi, `C-S-s` -> `scrot`, `W-l` -> `dm-tool lock`).
- `build\config\includes.chroot\etc\skel\.config\tint2\tint2rc` — плавающая панель снизу.
- `build\config\includes.chroot\etc\skel\.config\rofi\config.rasi` — меню приложений.
