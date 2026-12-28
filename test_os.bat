@echo off
chcp 65001 >nul
title Запуск YangerOS в QEMU
cd /d "%~dp0"

set "QEMU=%~dp0tools\qemu\qemu-system-x86_64.exe"
set "ISO=%~dp0YangerOS.iso"

if not exist "%QEMU%" (
    echo [ОШИБКА] Не найден QEMU: "%QEMU%"
    pause
    exit /b 1
)

if not exist "%ISO%" (
    echo [ОШИБКА] Не найден образ ОС: "%ISO%"
    pause
    exit /b 1
)

echo ==================================================
echo   Запуск YangerOS (Live ISO) в QEMU
echo   Память: 2048 МБ ОЗУ, 3 ядра CPU (TCG multi)
echo   Закройте окно QEMU для выхода.
echo ==================================================
echo.

"%QEMU%" ^
    -name "YangerOS" ^
    -machine q35 ^
    -accel tcg,thread=multi,tb-size=256 ^
    -cpu qemu64 ^
    -m 2048 ^
    -smp 3 ^
    -vga std ^
    -display sdl ^
    -boot d ^
    -cdrom "%ISO%" ^
    -netdev user,id=net0 ^
    -device virtio-net-pci,netdev=net0 ^
    -usb -device usb-tablet ^
    -rtc base=localtime

if errorlevel 1 (
    echo.
    echo [ОШИБКА] QEMU завершился с кодом %errorlevel%.
    pause
)
