#!/bin/bash
set -euo pipefail

HOST_URL="http://10.0.2.2:18080"
LOG_FILE="/root/bootstrap.log"
HEARTBEAT_PID=""

report() {
    echo "[BOOTSTRAP $(date +%H:%M:%S)] $*" | tee -a "$LOG_FILE"
    curl -fsS -X POST --data-binary "[VM $(date +%H:%M:%S)] $*" "$HOST_URL/log" >/dev/null 2>&1 || true
}

start_heartbeat() {
    (
        set +euo pipefail
        while true; do
            sleep 30
            ISO_SZ=$(stat -c%s /root/yangeros-build/binary/live/filesystem.squashfs 2>/dev/null | awk '{print int($1/1048576)}')
            MEM_AVAIL=$(awk '/MemAvailable:/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)
            SWAP_USED=$(awk '/SwapTotal:/ {t=$2} /SwapFree:/ {f=$2} END {print int((t-f)/1024)}' /proc/meminfo 2>/dev/null || echo 0)
            echo "[PROGRESS $(date +%H:%M:%S)] squashfs=${ISO_SZ:-0}MB mem_avail=${MEM_AVAIL}MB swap_used=${SWAP_USED}MB"
        done
    ) &
    HEARTBEAT_PID=$!
}

stop_heartbeat() {
    if [ -n "$HEARTBEAT_PID" ]; then
        kill "$HEARTBEAT_PID" 2>/dev/null || true
        HEARTBEAT_PID=""
    fi
}

on_exit() {
    rc=$?
    stop_heartbeat
    if [ "$rc" -ne 0 ]; then
        report "FAILED with exit code $rc"
        if [ -f /root/lb-build.log ]; then
            curl -fsS -X PUT --upload-file /root/lb-build.log "$HOST_URL/upload/lb-build.log" >/dev/null 2>&1 || true
        fi
        curl -fsS -X PUT --upload-file "$LOG_FILE" "$HOST_URL/upload/bootstrap.log" >/dev/null 2>&1 || true
        echo "===YANGEROS_BUILD_FAILED==="
    fi
    sync
    sleep 2
    poweroff -f || echo o > /proc/sysrq-trigger || true
}
trap on_exit EXIT

export DEBIAN_FRONTEND=noninteractive
export DPKG_FORCE="unsafe-io"

echo "[BOOTSTRAP] Starting inside Debian build VM..."
uname -a
df -h /
free -m

# Reduce ext4 fsync overhead during image building (safe since we sync before poweroff)
mount -o remount,rw,noatime,commit=600 / 2>/dev/null || true

# Ensure DNS works (replace broken systemd-resolved symlink if present)
if [ -L /etc/resolv.conf ] || [ ! -s /etc/resolv.conf ]; then
    rm -f /etc/resolv.conf
    printf "nameserver 10.0.2.3\nnameserver 1.1.1.1\n" > /etc/resolv.conf
fi
if ! getent hosts deb.debian.org >/dev/null 2>&1; then
    rm -f /etc/resolv.conf
    printf "nameserver 1.1.1.1\nnameserver 8.8.8.8\nnameserver 10.0.2.3\n" > /etc/resolv.conf
fi

# 1. Expand root partition if < 15G
ROOT_DEV=$(findmnt -n -o SOURCE /)
ROOT_SIZE_MB=$(df -m / | awk 'NR==2 {print $2}')
if [ "${ROOT_SIZE_MB:-0}" -lt 15000 ]; then
    echo "[BOOTSTRAP] Expanding rootfs on $ROOT_DEV (currently ${ROOT_SIZE_MB} MB)..."
    PKNAME=$(lsblk -no PKNAME "$ROOT_DEV" | head -n1)
    DISK="/dev/$PKNAME"
    PARTNUM=$(echo "$ROOT_DEV" | grep -oE '[0-9]+$')
    if ! command -v growpart >/dev/null 2>&1; then
        apt-get update -o Acquire::Retries=5 || true
        apt-get install -y --no-install-recommends cloud-guest-utils fdisk || true
    fi
    if command -v growpart >/dev/null 2>&1; then
        growpart "$DISK" "$PARTNUM" || true
    elif command -v sfdisk >/dev/null 2>&1; then
        echo ", +" | sfdisk -N "$PARTNUM" --no-reread "$DISK" || true
    fi
    command -v partx >/dev/null 2>&1 && partx -u "$DISK" || true
    resize2fs "$ROOT_DEV" || true
    df -h /
fi

# 2. Setup/enable 4 GB swapfile to protect low-RAM host
if [ ! -f /swapfile ]; then
    echo "[BOOTSTRAP] Creating 4G swapfile..."
    fallocate -l 4G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=4096 status=none
    chmod 600 /swapfile
    mkswap /swapfile >/dev/null
fi
swapon /swapfile 2>/dev/null || true
free -m

# 3. Install live-build toolchain (skip if already installed in reused VM disk)
if ! command -v lb >/dev/null 2>&1 || ! command -v xorriso >/dev/null 2>&1; then
    echo "[BOOTSTRAP] Installing live-build toolchain..."
    apt-get update -o Acquire::Retries=5
    apt-get install -y --no-install-recommends \
        live-build \
        debootstrap \
        squashfs-tools \
        xorriso \
        isolinux \
        syslinux-common \
        grub-pc-bin \
        grub-efi-amd64-bin \
        dosfstools \
        mtools \
        curl \
        tar \
        ca-certificates \
        gzip \
        zstd \
        dpkg-dev
else
    echo "[BOOTSTRAP] Toolchain already installed, skipping apt-get."
fi

# Ensure dpkg unsafe-io is enabled inside build VM
mkdir -p /etc/dpkg/dpkg.cfg.d
echo "force-unsafe-io" > /etc/dpkg/dpkg.cfg.d/00-unsafe-io

# Report existing build/cache state before downloading updated configs
if [ -d /root/yangeros-build ]; then
    echo "[BOOTSTRAP] Existing /root/yangeros-build state:"
    ls -la /root/yangeros-build | head -n 20 || true
    du -sh /root/yangeros-build/chroot /root/yangeros-build/cache /root/yangeros-cache 2>/dev/null || true
fi

report "Toolchain ready. Downloading updated YangerOS project.tar (preserving chroot & cache)..."

# 4. Update ONLY config/ and build.sh — preserve chroot/, .build/, and cache/!
mkdir -p /root/yangeros-build /root/yangeros-cache
curl -fsSL --retry 3 -o /root/project.tar "$HOST_URL/project.tar"
tar -xf /root/project.tar -C /root/yangeros-build
rm -f /root/project.tar
chmod +x /root/yangeros-build/build.sh
find /root/yangeros-build/config/hooks -type f -exec chmod +x {} + || true

# Clean previous log before new run
rm -f /root/lb-build.log
report "Starting live-build (build.sh)..."
start_heartbeat

# 5. Run build.sh
bash /root/yangeros-build/build.sh 2>&1 | tee -a "$LOG_FILE"
stop_heartbeat

ISO_PATH="/root/yangeros-build/YangerOS.iso"
if [ ! -f "$ISO_PATH" ]; then
    report "ERROR: YangerOS.iso was not created!"
    exit 1
fi

ISO_SIZE=$(stat -c%s "$ISO_PATH")
report "YangerOS.iso ready (${ISO_SIZE} bytes). Uploading to Windows host..."

# 6. Upload ISO and logs directly to host HTTP server
curl -f --retry 3 -X PUT --upload-file "$ISO_PATH" "$HOST_URL/upload/YangerOS.iso"
if [ -f "${ISO_PATH}.sha256" ]; then
    curl -fsS -X PUT --upload-file "${ISO_PATH}.sha256" "$HOST_URL/upload/YangerOS.iso.sha256" || true
fi
if [ -f /root/yangeros-cache/cache-summary.txt ]; then
    curl -fsS -X PUT --upload-file /root/yangeros-cache/cache-summary.txt "$HOST_URL/upload/cache-summary.txt" || true
fi
if [ -f /root/lb-build.log ]; then
    curl -fsS -X PUT --upload-file /root/lb-build.log "$HOST_URL/upload/lb-build.log" || true
fi
curl -fsS -X PUT --upload-file "$LOG_FILE" "$HOST_URL/upload/bootstrap.log" || true

report "Upload finished successfully! Persistent cache kept in D:\\nado\\MyOS\\cache\\builder.qcow2"

# Post-build cleanup (keeps chroot, /root/yangeros-cache, and toolchain intact for fast rebuilds)
echo "[CLEANUP] Removing temporary ISO staging files inside VM (keeping cache & chroot)..."
rm -rf /root/yangeros-build/binary \
       /root/yangeros-build/YangerOS.iso \
       /root/yangeros-build/YangerOS.iso.sha256 \
       /root/yangeros-build/live-image-*.hybrid.iso \
       /root/yangeros-build/.build/binary* \
       /root/yangeros-build/chroot/tmp/* \
       /root/yangeros-build/chroot/var/tmp/* \
       /root/project.tar \
       /tmp/* 2>/dev/null || true
echo "[CLEANUP] Done. Cache preserved:"
du -sh /root/yangeros-cache /root/yangeros-build/chroot 2>/dev/null || true

echo "===YANGEROS_BUILD_SUCCESS==="
