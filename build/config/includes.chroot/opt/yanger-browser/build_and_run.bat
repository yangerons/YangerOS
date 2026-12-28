@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "RUSTUP_HOME=D:\nado\rust\rustup"
set "CARGO_HOME=D:\nado\rust\cargo"
set "PATH=D:\nado\rust\cargo\bin;D:\nado\rust\rustup\toolchains\stable-x86_64-pc-windows-gnullvm\lib\rustlib\x86_64-pc-windows-gnullvm\bin;%PATH%"

echo === Сборка и запуск YangerBrowser (Release) ===
cargo run --release
if errorlevel 1 (
    echo.
    echo [ОШИБКА] Сборка завершилась с ошибкой.
    pause
)
