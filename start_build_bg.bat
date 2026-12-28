@echo off
chcp 65001 >nul
setlocal
title Запуск фоновой сборки YangerOS
cd /d "%~dp0"

set "ROOT=%~dp0"
set "QEMU=%ROOT%tools\qemu\qemu-system-x86_64.exe"
set "DISK=%ROOT%cache\builder.qcow2"
set "SCRIPT=%ROOT%scripts\vm_builder.py"
set "LOG=%ROOT%build_live.log"

if not exist "%QEMU%" (
    echo [ОШИБКА] Не найден QEMU: "%QEMU%"
    pause
    exit /b 1
)

if not exist "%DISK%" (
    echo [ОШИБКА] Не найден кэш-диск сборки: "%DISK%"
    pause
    exit /b 1
)

if not exist "%SCRIPT%" (
    echo [ОШИБКА] Не найден скрипт сборки: "%SCRIPT%"
    pause
    exit /b 1
)

tasklist /FI "IMAGENAME eq qemu-system-x86_64.exe" /NH 2>nul | find /I "qemu-system-x86_64.exe" >nul
if not errorlevel 1 (
    echo [ИНФО] Сборка уже запущена ^(qemu-system-x86_64.exe работает^).
    echo Открываю монитор watch_build.bat...
    if exist "%ROOT%watch_build.bat" start "" "%ROOT%watch_build.bat"
    exit /b 0
)

if exist "%ROOT%YangerOS.iso" (
    echo [ИНФО] Сохраняю резервную копию текущего ISO в YangerOS_old.iso...
    copy /y "%ROOT%YangerOS.iso" "%ROOT%YangerOS_old.iso" >nul
)

echo [%DATE% %TIME%] Старт фоновой сборки YangerOS > "%LOG%"
start "YangerOS-Builder" /min cmd /c "python -X utf8 -u ""%SCRIPT%"" >> ""%LOG%"" 2>&1"

echo.
echo [ОК] Фоновая сборка YangerOS запущена (свёрнутое окно YangerOS-Builder).
echo      Кэш:  %DISK%
echo      Логи: %LOG% и %ROOT%cache\logs\serial.log
echo.
echo Для мониторинга каждые 5 сек запусти watch_build.bat
timeout /t 4 >nul
