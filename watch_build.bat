@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
title YangerOS Live Monitor

set "ROOT=E:\nado\MyOS"
set "SERLOG=%ROOT%\cache\logs\serial.log"
set "QCOW=%ROOT%\cache\builder.qcow2"
set "PART=%ROOT%\cache\YangerOS.iso.part"
set "ISO=%ROOT%\YangerOS.iso"
set "INTERVAL=5"
set "EXPECTED_SQ_MB=1450"

echo === YANGEROS LIVE MONITOR ===
echo Папка: %ROOT%
echo Лог:   %SERLOG%
echo Обновление каждые %INTERVAL% сек. (Ctrl+C — закрыть монитор, сборка продолжит работу)

:loop
echo.
echo ---------------- [%TIME%] ----------------

REM Проверка активности QEMU
set "QEMU_ALIVE=0"
for /f "usebackq delims=" %%Q in (`powershell -NoProfile -Command "$p = Get-Process qemu-system-x86_64 -ErrorAction SilentlyContinue | Select-Object -First 1; if ($p) { '1|' + [math]::Round($p.WorkingSet64/1MB,1) + '|' + [math]::Round($p.CPU,1) } else { '0' }"`) do (
    for /f "tokens=1,2,3 delims=|" %%A in ("%%Q") do (
        set "QEMU_ALIVE=%%A"
        set "QEMU_RAM=%%B"
        set "QEMU_CPU=%%C"
    )
)

if "!QEMU_ALIVE!"=="1" (
    echo Статус VM: [РАБОТАЕТ] QEMU RAM: !QEMU_RAM! MB ^| CPU: !QEMU_CPU! s
) else (
    echo Статус VM: [ОСТАНОВЛЕНА]
)

REM Последний этап, распаковываемый пакет и примерный процент сборки из serial.log
for /f "usebackq delims=" %%S in (`powershell -NoProfile -Command "if (Test-Path -LiteralPath '%SERLOG%') { $lines = Get-Content -LiteralPath '%SERLOG%' -Tail 80 -ErrorAction SilentlyContinue | Where-Object { $_.Trim() -ne '' }; $step = ($lines | Select-String -Pattern '\[STEP\]|\[PROGRESS\]|\[YangerOS\]|lb binary|mksquashfs|xorriso|YANGEROS_BUILD' | Select-Object -Last 1); $pkg = ($lines | Select-String -Pattern 'Unpacking |Setting up |Selecting previously unselected package ' | Select-Object -Last 1); $pct = 5; $all = ($lines -join \"`n\"); if ($all -match 'squashfs=(\d+)MB') { $sq = [int]$matches[1]; $pct = [math]::Min(90, 30 + [math]::Round(($sq / %EXPECTED_SQ_MB%) * 60)) } elseif ($all -match '\[STEP\] 5\.') { $pct = 30 } elseif ($all -match '\[STEP\] 4\.') { $pct = 25 } elseif ($all -match '\[STEP\] 3\.') { $pct = 20 } elseif ($all -match '\[STEP\] 2\.') { $pct = 15 } elseif ($all -match '\[STEP\] 1\.') { $pct = 10 }; if (Test-Path -LiteralPath '%PART%') { $pct = 95 }; if ($all -match 'Build completed successfully|Upload finished') { $pct = 100 }; $st = if ($step) { $step.Line.Trim() } else { 'Ожидание вывода этапа...' }; $pk = if ($pkg) { $pkg.Line.Trim() } else { 'нет (идёт упаковка/настройка)' }; Write-Output ($pct.ToString() + '|' + $st + '|' + $pk) } else { '0|Лог пока не создан|нет' }"`) do (
    for /f "tokens=1,2,3 delims=|" %%A in ("%%S") do (
        set "PCT=%%A"
        set "STAGE=%%B"
        set "PKG=%%C"
    )
)
echo Прогресс:  ~!PCT!%%
echo Этап:      !STAGE!
echo Пакет:     !PKG!

REM Состояние кэша и промежуточной загрузки ISO
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "$out=@(); if (Test-Path -LiteralPath '%QCOW%') { $q=Get-Item -LiteralPath '%QCOW%'; $out += ('builder.qcow2: ' + [math]::Round($q.Length/1MB,1) + ' MB (' + $q.LastWriteTime.ToString('HH:mm:ss') + ')') }; if (Test-Path -LiteralPath '%PART%') { $p=Get-Item -LiteralPath '%PART%'; $out += (' | Загрузка ISO: ' + [math]::Round($p.Length/1MB,1) + ' MB') }; if (Test-Path -LiteralPath '%ISO%') { $i=Get-Item -LiteralPath '%ISO%'; $out += (' | Готовый ISO: ' + [math]::Round($i.Length/1MB,1) + ' MB (' + $i.LastWriteTime.ToString('dd.MM HH:mm:ss') + ')') }; $out -join ''"`) do set "DISK_INFO=%%D"
echo Файлы:     !DISK_INFO!

echo.
echo --- Последние строки лога ---
powershell -NoProfile -Command "if (Test-Path -LiteralPath '%SERLOG%') { Get-Content -LiteralPath '%SERLOG%' -Tail 25 -ErrorAction SilentlyContinue | Where-Object { $_.Trim() -ne '' } | Select-Object -Last 4 }"

if "!QEMU_ALIVE!"=="0" (
    echo.
    echo [DONE] QEMU не запущен. Нажмите любую клавишу для выхода.
    pause >nul
    exit /b 0
)

timeout /t %INTERVAL% /nobreak >nul
goto loop
