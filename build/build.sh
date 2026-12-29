#!/bin/bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
export DPKG_FORCE="unsafe-io"
WORKDIR="/root/yangeros-build"
CACHE_DIR="/root/yangeros-cache"
LOG="/root/lb-build.log"
HOST_URL="http://10.0.2.2:18080"

mkdir -p "$CACHE_DIR"
: > "$LOG"
cd "$WORKDIR"

step_ok() { echo "[STEP] $1: ОК"; }

# Ensure persistent cache symlink and clean stale locks/mounts
if [ -d "$WORKDIR/cache" ] && [ ! -L "$WORKDIR/cache" ]; then
    cp -a "$WORKDIR/cache/." "$CACHE_DIR/" 2>/dev/null || true
    rm -rf "$WORKDIR/cache"
fi
ln -sfn "$CACHE_DIR" "$WORKDIR/cache"
rm -f "$WORKDIR/.lock" "$WORKDIR/.build"/*.lock "$WORKDIR"/.build/lock 2>/dev/null || true
for m in chroot/dev/pts chroot/dev chroot/proc chroot/sys chroot/run; do
    mountpoint -q "$WORKDIR/$m" && umount -l "$WORKDIR/$m" 2>/dev/null || true
done

# Use zstd compression for faster squashfs (faster than gzip)
# Note: zstd requires live-build with squashfs-tools v4.4+

# Clean ONLY stale binary output; keep completed chroot and cache intact
rm -rf "$WORKDIR/binary" "$WORKDIR/.build/binary"* "$WORKDIR"/live-image-*.hybrid.iso

DEB_NAME="thorium-browser_159.0.8154.74_SSE3.deb"

# Mount virtual filesystems inside chroot
mount -t proc proc "$WORKDIR/chroot/proc"
mount -t sysfs sysfs "$WORKDIR/chroot/sys"
mount --bind /dev "$WORKDIR/chroot/dev"
mount -t devpts devpts "$WORKDIR/chroot/dev/pts"
cp -f /etc/resolv.conf "$WORKDIR/chroot/etc/resolv.conf" 2>/dev/null || true
mkdir -p "$WORKDIR/chroot/etc/dpkg/dpkg.cfg.d"
echo "force-unsafe-io" > "$WORKDIR/chroot/etc/dpkg/dpkg.cfg.d/00-unsafe-io"
DEBIAN_FRONTEND=noninteractive chroot "$WORKDIR/chroot" dpkg --configure -a || true

cleanup_mounts() {
    rm -f "$WORKDIR/chroot/tmp/$DEB_NAME" "$WORKDIR/chroot/etc/dpkg/dpkg.cfg.d/00-unsafe-io" || true
    for m in chroot/dev/pts chroot/dev chroot/proc chroot/sys; do
        mountpoint -q "$WORKDIR/$m" && umount -l "$WORKDIR/$m" 2>/dev/null || true
    done
}
trap cleanup_mounts EXIT

# Prepare apt sources inside chroot temporarily if absent
TEMP_SRC=0
if [ ! -s "$WORKDIR/chroot/etc/apt/sources.list" ] && ! ls "$WORKDIR/chroot/etc/apt/sources.list.d/"*.list >/dev/null 2>&1 && ! ls "$WORKDIR/chroot/etc/apt/sources.list.d/"*.sources >/dev/null 2>&1; then
    echo "deb http://deb.debian.org/debian/ trixie main contrib non-free-firmware" > "$WORKDIR/chroot/etc/apt/sources.list"
    TEMP_SRC=1
fi

# Step 1: Remove Thorium (if installed) and prepare for YangerBrowser
rm -f "$WORKDIR/chroot/home/yanger/Desktop/winecfg.desktop" \
      "$WORKDIR/chroot/etc/skel/Desktop/winecfg.desktop" \
      "$WORKDIR/chroot/usr/share/applications/yanger-winecfg.desktop" \
      "$WORKDIR/chroot/usr/share/applications/wine-exe.desktop"
DEBIAN_FRONTEND=noninteractive chroot "$WORKDIR/chroot" apt-get purge -y -qq thorium-browser 2>/dev/null || true

# Install build deps for YangerBrowser
if [ -f "$WORKDIR/config/includes.chroot/opt/yanger-browser/Cargo.toml" ]; then
    MISSING_BUILD=""
    for p in cargo rustc libwebkit2gtk-4.1-dev libgtk-3-dev pkg-config; do
        if ! chroot "$WORKDIR/chroot" dpkg -s "$p" >/dev/null 2>&1; then
            MISSING_BUILD="$MISSING_BUILD $p"
        fi
    done
    if [ -n "$MISSING_BUILD" ]; then
        chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c "
        export DEBIAN_FRONTEND=noninteractive
        export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
        apt-get update -qq -o Acquire::Retries=5 -o Acquire::Check-Valid-Until=false
        apt-get install -y -qq --no-install-recommends $MISSING_BUILD
        apt-get clean -qq
        rm -rf /var/lib/apt/lists/*
        " >>"$LOG" 2>&1
        step_ok "1. Установлены зависимости для сборки YangerBrowser:$MISSING_BUILD"
    fi

    # Build YangerBrowser
    mkdir -p "$WORKDIR/chroot/opt"
    cp -a "$WORKDIR/config/includes.chroot/opt/yanger-browser" "$WORKDIR/chroot/opt/"
    if [ ! -f "$WORKDIR/chroot/usr/local/bin/yanger-browser" ] || find "$WORKDIR/config/includes.chroot/opt/yanger-browser" -type f ! -path '*/target/*' -newer "$WORKDIR/chroot/usr/local/bin/yanger-browser" -print -quit | grep -q .; then
        chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c "
        cd /opt/yanger-browser
        cargo generate-lockfile
        cargo update field-offset --precise 0.3.6 || true
        cargo build --release
        cp target/release/yanger-browser /usr/local/bin/yanger-browser
        chmod 755 /usr/local/bin/yanger-browser
        " >>"$LOG" 2>&1
        step_ok "1. Собран YangerBrowser"
    else
        step_ok "1. YangerBrowser уже установлен (из кэша)"
    fi

    # Build YangerSteam
    if [ -f "$WORKDIR/config/includes.chroot/opt/yanger-steam/Cargo.toml" ]; then
        mkdir -p "$WORKDIR/chroot/opt"
        cp -a "$WORKDIR/config/includes.chroot/opt/yanger-steam" "$WORKDIR/chroot/opt/"
        if [ ! -f "$WORKDIR/chroot/usr/local/bin/yanger-steam" ] || find "$WORKDIR/config/includes.chroot/opt/yanger-steam" -type f ! -path '*/target/*' -newer "$WORKDIR/chroot/usr/local/bin/yanger-steam" -print -quit | grep -q .; then
            chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c "cd /opt/yanger-steam && cargo generate-lockfile && (cargo update field-offset --precise 0.3.6 || true) && cargo build --release && cp target/release/yangersteam /usr/local/bin/yanger-steam && chmod 755 /usr/local/bin/yanger-steam" >>"$LOG" 2>&1
            step_ok "1. Собран YangerSteam"
        fi
    fi

    # Build YangerFiles
    if [ -f "$WORKDIR/config/includes.chroot/opt/yanger-files/Cargo.toml" ]; then
        mkdir -p "$WORKDIR/chroot/opt"
        cp -a "$WORKDIR/config/includes.chroot/opt/yanger-files" "$WORKDIR/chroot/opt/"
        if [ ! -f "$WORKDIR/chroot/usr/local/bin/yanger-files" ] || find "$WORKDIR/config/includes.chroot/opt/yanger-files" -type f ! -path '*/target/*' -newer "$WORKDIR/chroot/usr/local/bin/yanger-files" -print -quit | grep -q .; then
            chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c "cd /opt/yanger-files && cargo generate-lockfile && (cargo update field-offset --precise 0.3.6 || true) && cargo build --release && cp target/release/yangerfiles /usr/local/bin/yanger-files && chmod 755 /usr/local/bin/yanger-files" >>"$LOG" 2>&1
            step_ok "1. Собран YangerFiles"
        fi
    fi

    # Build YangerMixer
    if [ -f "$WORKDIR/config/includes.chroot/opt/yanger-mixer/Cargo.toml" ]; then
        mkdir -p "$WORKDIR/chroot/opt"
        cp -a "$WORKDIR/config/includes.chroot/opt/yanger-mixer" "$WORKDIR/chroot/opt/"
        if [ ! -f "$WORKDIR/chroot/usr/local/bin/yanger-mixer" ] || find "$WORKDIR/config/includes.chroot/opt/yanger-mixer" -type f ! -path '*/target/*' -newer "$WORKDIR/chroot/usr/local/bin/yanger-mixer" -print -quit | grep -q .; then
            chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c "cd /opt/yanger-mixer && cargo generate-lockfile && (cargo update field-offset --precise 0.3.6 || true) && cargo build --release && bin=\$(find target/release -maxdepth 1 -type f -executable | head -n 1) && cp \"\$bin\" /usr/local/bin/yanger-mixer && chmod 755 /usr/local/bin/yanger-mixer" >>"$LOG" 2>&1
            step_ok "1. Собран YangerMixer"
        fi
    fi

    # Build native Yanger Task Manager and Settings (GTK3, no Python runtime).
    for app in yanger-taskmgr yanger-settings; do
        if [ -f "$WORKDIR/config/includes.chroot/opt/$app/Cargo.toml" ]; then
            mkdir -p "$WORKDIR/chroot/opt"
            cp -a "$WORKDIR/config/includes.chroot/opt/$app" "$WORKDIR/chroot/opt/"
            if [ ! -f "$WORKDIR/chroot/usr/local/bin/$app" ] || find "$WORKDIR/config/includes.chroot/opt/$app" -type f ! -path '*/target/*' -newer "$WORKDIR/chroot/usr/local/bin/$app" -print -quit | grep -q .; then
                chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c "cd /opt/$app && cargo generate-lockfile && (cargo update field-offset --precise 0.3.6 || true) && cargo build --release && cp target/release/$app /usr/local/bin/$app && chmod 755 /usr/local/bin/$app" >>"$LOG" 2>&1
                step_ok "1. Собран $app"
            fi
        fi
    done
fi

# Step 2: Install only missing packages (LightDM greeter, GTK3 and runtime tools)
chroot "$WORKDIR/chroot" dpkg --add-architecture i386 || true
MISSING=""
for p in lightdm lightdm-gtk-greeter gir1.2-lightdm-1 adwaita-icon-theme gnome-themes-extra fonts-noto-core gdebi scrot xcape firmware-amd-graphics xserver-xorg-video-ati python3-gi gir1.2-gtk-3.0 network-manager network-manager-gnome steam-installer cups-client system-config-printer usbutils xinput x11-xkb-utils xcvt zstd zram-tools pkexec lxpolkit p7zip-full xarchiver pulseaudio-utils; do
    if ! chroot "$WORKDIR/chroot" dpkg -s "$p" >/dev/null 2>&1; then
        MISSING="$MISSING $p"
    fi
done
if [ -n "$MISSING" ]; then
    chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c "
export DEBIAN_FRONTEND=noninteractive
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
apt-get update -qq -o Acquire::Retries=5 -o Acquire::Check-Valid-Until=false
apt-get install -y -qq --no-install-recommends -o Dpkg::Options::=--force-unsafe-io $MISSING
apt-get clean -qq
rm -rf /var/lib/apt/lists/*
" >>"$LOG" 2>&1
    step_ok "2. Доустановлены пакеты:$MISSING"
else
    step_ok "2. Все пакеты LightDM и диспетчера задач уже установлены (из кэша)"
fi

[ "$TEMP_SRC" = "1" ] && rm -f "$WORKDIR/chroot/etc/apt/sources.list" || true

# Step 3: Copy updated configs into chroot and apply for user yanger
mkdir -p "$WORKDIR/chroot/etc/skel/.config" "$WORKDIR/chroot/usr/share/themes/YangerDark" "$WORKDIR/chroot/etc/lightdm" "$WORKDIR/chroot/etc/default"
cp -a "$WORKDIR/config/includes.chroot/etc/skel/.config/." "$WORKDIR/chroot/etc/skel/.config/"
cp -a "$WORKDIR/config/includes.chroot/usr/share/themes/YangerDark/." "$WORKDIR/chroot/usr/share/themes/YangerDark/"
cp -f "$WORKDIR/config/includes.chroot/etc/lightdm/lightdm.conf" "$WORKDIR/chroot/etc/lightdm/lightdm.conf"
cp -f "$WORKDIR/config/includes.chroot/etc/lightdm/lightdm-gtk-greeter.conf" "$WORKDIR/chroot/etc/lightdm/lightdm-gtk-greeter.conf"
cp -f "$WORKDIR/config/includes.chroot/etc/default/zramswap" "$WORKDIR/chroot/etc/default/zramswap"
install -D -m 755 "$WORKDIR/config/includes.chroot/usr/local/bin/yanger-create-account" "$WORKDIR/chroot/usr/local/bin/yanger-create-account"
install -D -m 755 "$WORKDIR/config/includes.chroot/usr/local/bin/yanger-greeter.py" "$WORKDIR/chroot/usr/local/bin/yanger-greeter.py"
install -D -m 644 "$WORKDIR/config/includes.chroot/usr/share/xgreeters/yanger-greeter.desktop" "$WORKDIR/chroot/usr/share/xgreeters/yanger-greeter.desktop"
chmod -R a+rX "$WORKDIR/chroot/etc/skel/.config" "$WORKDIR/chroot/usr/share/themes/YangerDark"
if [ -d "$WORKDIR/config/includes.chroot/usr/share/themes/yangeros-greeter" ]; then
    mkdir -p "$WORKDIR/chroot/usr/share/themes/yangeros-greeter"
    cp -a "$WORKDIR/config/includes.chroot/usr/share/themes/yangeros-greeter/." "$WORKDIR/chroot/usr/share/themes/yangeros-greeter/"
    chmod -R a+rX "$WORKDIR/chroot/usr/share/themes/yangeros-greeter"
fi

# Native Yanger task manager and settings binaries are produced in Step 1.
# Keep this stage focused on configuration files; the binaries already live in
# the chroot and must not be copied over themselves.
mkdir -p "$WORKDIR/chroot/usr/share/applications"
chmod +x "$WORKDIR/chroot/etc/skel/.config/openbox/autostart" 2>/dev/null || true

chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c '
if id yanger >/dev/null 2>&1; then
    mkdir -p /home/yanger/.config
    cp -a /etc/skel/.config/. /home/yanger/.config/
    chown -R yanger:yanger /home/yanger/.config
fi
' >>"$LOG" 2>&1
chmod 755 "$WORKDIR/chroot/usr/local/bin/"* 2>/dev/null || true
step_ok "3. Копирование конфигов и применение настроек YangerOS"

# Step 4: Connect custom LightDM greeter gtk.css
mkdir -p "$WORKDIR/chroot/var/lib/lightdm/.config/gtk-3.0"
cp -f "$WORKDIR/config/includes.chroot/usr/share/themes/yangeros-greeter/gtk-3.0/gtk.css" \
      "$WORKDIR/chroot/var/lib/lightdm/.config/gtk-3.0/gtk.css"
chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c '
chown -R lightdm:lightdm /var/lib/lightdm/.config
chmod 644 /var/lib/lightdm/.config/gtk-3.0/gtk.css
' >>"$LOG" 2>&1
step_ok "4. Подключение стиля экрана входа gtk.css (lightdm:lightdm)"

# Step 5: Disable tty1 autologin + startx and enable lightdm
rm -f "$WORKDIR/chroot/etc/systemd/system/getty@tty1.service.d/zz-autologin.conf" \
      "$WORKDIR/chroot/etc/systemd/system/getty@tty1.service.d/autologin.conf"
if [ -f "$WORKDIR/chroot/etc/skel/.bash_profile" ]; then
    cat > "$WORKDIR/chroot/etc/skel/.bash_profile" << 'EOF'
# Login shell profile (LightDM manages graphical sessions)
EOF
    chmod 644 "$WORKDIR/chroot/etc/skel/.bash_profile"
fi
if [ -f "$WORKDIR/chroot/home/yanger/.bash_profile" ]; then
    cat > "$WORKDIR/chroot/home/yanger/.bash_profile" << 'EOF'
# Login shell profile (LightDM manages graphical sessions)
EOF
    chroot "$WORKDIR/chroot" chown yanger:yanger /home/yanger/.bash_profile
fi
chroot "$WORKDIR/chroot" /bin/bash -eo pipefail -c '
systemctl enable lightdm.service
systemctl enable zramswap.service
systemctl enable NetworkManager.service
systemctl set-default graphical.target
' >>"$LOG" 2>&1
step_ok "5. Отключение автовхода tty1/startx и включение lightdm"

# Clean up Wine remnants and disable heavy services
DEBIAN_FRONTEND=noninteractive chroot "$WORKDIR/chroot" apt-get purge -y -qq 'wine*' winetricks 2>/dev/null || true
DEBIAN_FRONTEND=noninteractive chroot "$WORKDIR/chroot" apt-get autoremove -y -qq 2>/dev/null || true
for app in picom.desktop rofi.desktop rofi-theme-selector.desktop tint2.desktop tint2conf.desktop pcmanfm-desktop-pref.desktop pcmanfm.desktop gdebi.desktop htop.desktop nm-applet.desktop network-manager-applet.desktop lxpolkit.desktop yanger-power.desktop; do
    f="$WORKDIR/chroot/usr/share/applications/$app"
    if [ -f "$f" ] && ! grep -q "^NoDisplay=true" "$f"; then
        echo "NoDisplay=true" >> "$f"
    fi
done
# Never start the NetworkManager tray applet in the low-memory session; nmcli
# and Yanger Settings remain available for all network operations.
for f in "$WORKDIR/chroot/etc/xdg/autostart/"*nm-applet*.desktop "$WORKDIR/chroot/etc/xdg/autostart/"*network-manager-applet*.desktop; do
    if [ -f "$f" ] && ! grep -q '^Hidden=true$' "$f"; then
        echo "Hidden=true" >> "$f"
    fi
done
if [ -f "$WORKDIR/chroot/usr/share/applications/lxterminal.desktop" ]; then
    sed -i 's/^Name=.*/Name=Terminal/; s/^Name\[ru\]=.*/Name[ru]=Terminal/' "$WORKDIR/chroot/usr/share/applications/lxterminal.desktop"
fi
if [ -f "$WORKDIR/chroot/usr/share/applications/pcmanfm.desktop" ]; then
    sed -i 's/^Name=.*/Name=Файловый менеджер/; s/^Name\[ru\]=.*/Name[ru]=Файловый менеджер/' "$WORKDIR/chroot/usr/share/applications/pcmanfm.desktop"
fi
# Steam is available on demand through its launcher, but must not consume RAM
# in every live session through a package-provided XDG autostart entry.
for f in "$WORKDIR/chroot/etc/xdg/autostart/"*steam*.desktop; do
    if [ -f "$f" ] && ! grep -q '^Hidden=true$' "$f"; then
        echo "Hidden=true" >> "$f"
    fi
done
chroot "$WORKDIR/chroot" /bin/bash -c '
for svc in bluetooth.service cups.service avahi-daemon.service ModemManager.service cron.service atd.service packagekit.service; do
    systemctl disable "$svc" 2>/dev/null || true
    systemctl mask "$svc" 2>/dev/null || true
done
' >>"$LOG" 2>&1 || true

# Cleanly unmount before lb binary
cleanup_mounts
trap - EXIT

# Step 6: Repack squashfs and build YangerOS.iso
lb config noauto \
    --mode debian \
    --distribution trixie \
    --architectures amd64 \
    --archive-areas "main contrib non-free-firmware" \
    --parent-mirror-bootstrap "http://deb.debian.org/debian/" \
    --parent-mirror-chroot "http://deb.debian.org/debian/" \
    --parent-mirror-binary "http://deb.debian.org/debian/" \
    --mirror-bootstrap "http://deb.debian.org/debian/" \
    --mirror-chroot "http://deb.debian.org/debian/" \
    --mirror-binary "http://deb.debian.org/debian/" \
    --cache true \
    --cache-indices true \
    --cache-packages true \
    --cache-stages bootstrap \
    --debootstrap-options "--cache-dir=/root/yangeros-cache/debootstrap" \
    --apt-recommends false \
    --apt-indices false \
    --apt-options "--yes -o Acquire::Retries=5 -o Dpkg::Options::=--force-unsafe-io" \
    --memtest none \
    --win32-loader false \
    --firmware-binary false \
    --firmware-chroot false \
    --binary-images iso-hybrid \
    --bootloaders "syslinux,grub-efi" \
    --iso-application "YangerOS" \
    --iso-publisher "YangerOS" \
    --iso-volume "YANGEROS" \
    --debian-installer none \
    --bootappend-live "boot=live components hostname=yangeros username=yanger user-fullname=Yanger locales=ru_RU.UTF-8,en_US.UTF-8 keyboard-layouts=us,ru keyboard-options=grp:alt_shift_toggle" \
    --chroot-squashfs-compression-type zstd \
    --chroot-squashfs-compression-level 1 \
    --compression gzip >>"$LOG" 2>&1

export MKSQUASHFS_OPTIONS="-b 256K -processors 2"
find config/hooks -type f -exec chmod +x {} + || true

lb binary >>"$LOG" 2>&1

ISO_FILE=$(ls -1 live-image-*.hybrid.iso 2>/dev/null | head -n 1 || true)
if [ -z "$ISO_FILE" ]; then
    echo "[STEP] 6. Сборка YangerOS.iso: Ошибка (файл ISO не найден)" >&2
    tail -n 20 "$LOG" >&2
    exit 1
fi

mv -f "$ISO_FILE" "$WORKDIR/YangerOS.iso"
sha256sum "$WORKDIR/YangerOS.iso" > "$WORKDIR/YangerOS.iso.sha256"
step_ok "6. Перепаковка filesystem.squashfs и сборка YangerOS.iso"
echo "[YangerOS] Build completed successfully!"
