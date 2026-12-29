#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Диспетчер задач для YangerOS (Debian 13 + Openbox + Tint2 + Picom).
Стек: Python 3 + GTK3 (PyGObject) + Cairo + psutil.

Особенности:
- Все характеристики оборудования определяются при запуске (/proc/cpuinfo,
  /sys/block, lsblk -J, psutil) — никаких зашитых моделей и демо-данных.
- Опрашиваются только данные открытой вкладки; на вкладке «Автозагрузка»
  и при свёрнутом окне опрос полностью останавливается.
- Процессы: psutil.process_iter с минимальным набором attrs, обновление
  ListStore на месте без пересоздания и потери прокрутки/выделения.
- Производительность: динамический список всех физических дисков
  (без loop, ram, zram, sr) и всех сетевых интерфейсов (кроме lo)
  с автоопределением подключения/отключения флешек и адаптеров без перезапуска.
- Автозагрузка: ~/.config/openbox/autostart (с резервной копией .bak перед
  изменением), ~/.config/autostart и /etc/xdg/autostart (отключение через
  копию с Hidden=true) + подтверждение для важных служб сеанса.
"""

import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import deque

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import cairo  # noqa: E402
import psutil  # noqa: E402

APP_TITLE = "Диспетчер задач — YangerOS"
UPDATE_INTERVAL_SEC = 2.0
HISTORY_SECONDS = 60
HISTORY_LEN = int(HISTORY_SECONDS / UPDATE_INTERVAL_SEC) + 1  # 31 точка = 60 с

SKIP_BLOCK_PREFIXES = ("loop", "ram", "zram", "sr")
PROSE_WORDS = {
    "a", "an", "and", "at", "by", "do", "for", "from", "if", "in", "is",
    "it", "note", "of", "on", "or", "run", "see", "set", "the", "these",
    "this", "to", "use", "with", "example", "warning", "todo", "fixme",
}
OPENBOX_HINT_CMDS = {
    "picom", "tint2", "feh", "nitrogen", "nm-applet", "conky", "cbatticon",
    "volumeicon", "lxpolkit", "xset", "setxkbmap", "xrandr", "xscreensaver",
    "light-locker", "xfce4-power-manager", "xfsettingsd", "pipewire",
    "pulseaudio", "blueman-applet", "pasystray", "dunst", "copyq", "clipit",
    "numlockx", "unclutter", "redshift", "gxkb", "xxkb", "sleep", "sh",
    "bash", "eval", "env",
}
CRITICAL_STARTUP_KEYWORDS = (
    "picom", "tint2", "openbox", "xorg", "xinit", "dbus", "polkit",
    "lxpolkit", "pipewire", "pulseaudio", "nm-applet", "networkmanager",
    "xfsettingsd", "xset", "setxkbmap", "xrandr", "feh", "nitrogen",
    "power-manager", "volumeicon", "cbatticon", "systemd",
)
# Системные службы и компоненты окружения (включая picom, tint2, feh, conky, nm-applet),
# скрытые по умолчанию на вкладке «Автозагрузка»
SYSTEM_STARTUP_KEYWORDS = (
    "picom", "tint2", "openbox", "feh", "nitrogen", "conky",
    "nm-applet", "networkmanager", "volumeicon", "cbatticon",
    "blueman-applet", "pasystray", "dunst", "copyq", "clipit",
    "numlockx", "unclutter", "gxkb", "xxkb",
    "at-spi-dbus-bus", "at-spi", "dbus-update-activation-environment",
    "dbus-launch", "dbus-daemon", "gnome-keyring", "gcr-ssh-agent",
    "polkit", "lxpolkit", "policykit", "xdg-user-dirs", "xdg-desktop-portal",
    "systemd", "gvfs", "pipewire", "wireplumber", "pulseaudio",
    "im-launch", "fcitx5-autostart", "ibus-daemon", "geoclue",
    "tracker-miner", "evolution-alarm-notify", "spice-vdagent",
    "vboxclient", "vmware-user", "xfsettingsd", "power-manager",
    "light-locker", "xscreensaver", "orca-autostart", "brltty",
    "xset", "xrdb", "xmodmap", "setxkbmap", "xrandr",
    "org.gnome.evolution", "org.gnome.settingsdaemon",
)

# Тёмная плоская тема в духе диспетчера задач Windows 11
CSS = """
window, dialog {
    background-color: #191919;
    color: #f2f2f2;
    font-family: "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
}

.sidebar {
    background-color: #1f1f1f;
    border-right: 1px solid #2b2b2b;
}

.brand-title {
    color: #f2f2f2;
    font-weight: 600;
    font-size: 14px;
}

.brand-sub {
    color: #8f8f8f;
    font-size: 11px;
}

.nav-btn {
    background-image: none;
    background-color: transparent;
    color: #cfcfcf;
    border: none;
    border-radius: 6px;
    padding: 9px 12px;
    box-shadow: none;
    font-weight: 500;
}

.nav-btn:hover {
    background-color: #292929;
    color: #f5f5f5;
}

.nav-btn.active {
    background-color: #2d2d2d;
    color: #ffffff;
    box-shadow: inset 3px 0 0 #60cdff;
}

.page-title {
    font-size: 19px;
    font-weight: 600;
    color: #f5f5f5;
}

.section-title {
    font-size: 14px;
    font-weight: 600;
    color: #f2f2f2;
}

.muted-text {
    color: #9a9a9a;
    font-size: 12px;
}

.search-entry {
    background-image: none;
    background-color: #242424;
    color: #f2f2f2;
    border: 1px solid #353535;
    border-radius: 6px;
    padding: 5px 10px;
    min-height: 30px;
    box-shadow: none;
}

.search-entry:focus {
    border-color: #60cdff;
}

.flat-btn {
    background-image: none;
    background-color: #2a2a2a;
    color: #f0f0f0;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    padding: 5px 14px;
    min-height: 30px;
    box-shadow: none;
    font-weight: 500;
}

.flat-btn:hover {
    background-color: #343434;
    border-color: #464646;
}

.flat-btn:disabled {
    background-color: #222222;
    color: #636363;
    border-color: #2d2d2d;
}

.danger-btn {
    background-image: none;
    background-color: #362222;
    color: #ff9c97;
    border: 1px solid #5e2e2c;
    border-radius: 6px;
    padding: 5px 14px;
    min-height: 30px;
    box-shadow: none;
    font-weight: 500;
}

.danger-btn:hover {
    background-color: #c42b1c;
    color: #ffffff;
    border-color: #d94335;
}

.danger-btn:disabled {
    background-color: #222222;
    color: #636363;
    border-color: #2d2d2d;
}

.table-wrap {
    background-color: #202020;
    border: 1px solid #2e2e2e;
    border-radius: 6px;
}

treeview {
    background-color: #202020;
    color: #ebebeb;
    border: none;
}

treeview:selected,
treeview:selected:focus {
    background-color: #2f4354;
    color: #ffffff;
}

treeview.view header button {
    background-image: none;
    background-color: #242424;
    color: #b5b5b5;
    border: none;
    border-bottom: 1px solid #303030;
    border-right: 1px solid #2c2c2c;
    padding: 7px 10px;
    font-size: 12px;
    font-weight: 600;
    box-shadow: none;
}

treeview.view header button:hover {
    background-color: #2e2e2e;
    color: #ffffff;
}

.perf-rail {
    background-color: #1c1c1c;
    border: 1px solid #2a2a2a;
    border-radius: 6px;
}

.res-btn {
    background-image: none;
    background-color: transparent;
    color: #d6d6d6;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 7px 8px;
    box-shadow: none;
}

.res-btn:hover {
    background-color: #262626;
}

.res-btn.active {
    background-color: #2c2c2c;
    border-color: #3c3c3c;
    color: #ffffff;
}

.res-name {
    font-size: 12.5px;
    font-weight: 600;
    color: #f0f0f0;
}

.res-sub {
    font-size: 11px;
    color: #9a9a9a;
}

.perf-card {
    background-color: #202020;
    border: 1px solid #2e2e2e;
    border-radius: 6px;
}

.detail-value {
    color: #ffffff;
    font-size: 24px;
    font-weight: 600;
}

.detail-sub {
    color: #9f9f9f;
    font-size: 12px;
}

.stat-label {
    color: #8f8f8f;
    font-size: 11.5px;
}

.stat-value {
    color: #f0f0f0;
    font-size: 13px;
    font-weight: 600;
}

scrollbar trough {
    background-color: #1b1b1b;
    border: none;
}

scrollbar slider {
    background-color: #464646;
    border-radius: 4px;
    min-width: 6px;
    min-height: 24px;
    border: none;
}

scrollbar slider:hover {
    background-color: #606060;
}

.status-bar {
    background-color: #1b1b1b;
    border-top: 1px solid #292929;
}

.status-text {
    color: #9a9a9a;
    font-size: 11.5px;
}

.menu {
    background-color: #262626;
    border: 1px solid #3c3c3c;
    padding: 4px;
}

.menuitem {
    color: #f0f0f0;
    padding: 6px 12px;
    border-radius: 4px;
}

.menuitem:hover {
    background-color: #353535;
}
"""


# ---------------------------------------------------------------------------
# Форматирование и определение железа (без зашитых констант и демо-данных)
# ---------------------------------------------------------------------------


def format_bytes_rate(bps):
    if bps < 1024.0:
        return f"{bps:.0f} Б/с"
    if bps < 1024.0 * 1024.0:
        return f"{bps / 1024.0:.1f} КБ/с"
    return f"{bps / (1024.0 * 1024.0):.2f} МБ/с"


def format_bytes_size(num_bytes):
    if num_bytes < 1024.0:
        return f"{num_bytes:.0f} Б"
    if num_bytes < 1024.0 ** 2:
        return f"{num_bytes / 1024.0:.1f} КБ"
    if num_bytes < 1024.0 ** 3:
        return f"{num_bytes / (1024.0 ** 2):.1f} МБ"
    if num_bytes < 1024.0 ** 4:
        return f"{num_bytes / (1024.0 ** 3):.2f} ГБ"
    return f"{num_bytes / (1024.0 ** 4):.2f} ТБ"


def detect_cpu_info():
    """Читает модель ЦП из /proc/cpuinfo и количество ядер из psutil."""
    model = ""
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if ":" not in line:
                    continue
                key, val = line.split(":", 1)
                key_low = key.strip().lower()
                if key_low in ("model name", "hardware", "cpu model", "processor"):
                    candidate = val.strip()
                    if candidate and not candidate.isdigit():
                        model = candidate
                        if key_low == "model name":
                            break
    except OSError:
        pass

    if not model:
        model = platform.processor() or "Процессор"

    logical = psutil.cpu_count(logical=True) or os.cpu_count() or 1
    physical = psutil.cpu_count(logical=False) or logical
    return {
        "model": model,
        "physical_cores": physical,
        "logical_cores": logical,
    }


def _read_sysfs_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except OSError:
        return ""


def _should_skip_block(name):
    return name.startswith(SKIP_BLOCK_PREFIXES)


def _query_lsblk_disks():
    """Запрашивает список физических дисков через lsblk -J (при изменении состава)."""
    result = {}
    if not shutil.which("lsblk"):
        return result
    try:
        proc = subprocess.run(
            ["lsblk", "-J", "-b", "-d", "-o", "NAME,MODEL,VENDOR,SIZE,TRAN,RM,TYPE"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return result
        payload = json.loads(proc.stdout)
        for dev in payload.get("blockdevices", []):
            name = dev.get("name") or ""
            dev_type = (dev.get("type") or "").lower()
            if not name or _should_skip_block(name):
                continue
            if dev_type and dev_type != "disk":
                continue
            size = int(dev.get("size") or 0)
            if size <= 0:
                continue
            vendor = (dev.get("vendor") or "").strip()
            model = (dev.get("model") or "").strip()
            full_model = " ".join(x for x in (vendor, model) if x).strip()
            tran = (dev.get("tran") or "").strip().upper()
            rm = bool(dev.get("rm"))
            result[name] = {
                "name": name,
                "model": full_model or name,
                "size": size,
                "transport": tran,
                "removable": rm or tran == "USB",
            }
    except Exception:
        return {}
    return result


def scan_physical_disks(use_lsblk=True):
    """Определяет физические диски из /sys/block (с дополнением через lsblk -J)."""
    disks = {}
    block_root = "/sys/block"
    try:
        names = sorted(os.listdir(block_root))
    except OSError:
        return disks

    lsblk_map = _query_lsblk_disks() if use_lsblk else {}

    for name in names:
        if _should_skip_block(name):
            continue
        dev_dir = os.path.join(block_root, name)
        sectors_text = _read_sysfs_text(os.path.join(dev_dir, "size"))
        try:
            sectors = int(sectors_text) if sectors_text else 0
        except ValueError:
            sectors = 0
        size_bytes = sectors * 512
        if size_bytes <= 0:
            continue

        if name in lsblk_map:
            disks[name] = lsblk_map[name]
            continue

        vendor = _read_sysfs_text(os.path.join(dev_dir, "device", "vendor"))
        model = _read_sysfs_text(os.path.join(dev_dir, "device", "model"))
        full_model = " ".join(x for x in (vendor, model) if x).strip()
        rm_flag = _read_sysfs_text(os.path.join(dev_dir, "removable")) == "1"

        disks[name] = {
            "name": name,
            "model": full_model or name,
            "size": size_bytes,
            "transport": "USB" if rm_flag else "",
            "removable": rm_flag,
        }

    return disks


def resolve_partition_parent_disk(device_path, known_disks):
    """Находит родительский физический диск для раздела /dev/... через sysfs."""
    if not device_path or not device_path.startswith("/dev/"):
        return None
    real = os.path.realpath(device_path)
    base = os.path.basename(real)
    if base in known_disks:
        return base

    sys_entry = os.path.join("/sys/class/block", base)
    if os.path.exists(sys_entry):
        real_sys = os.path.realpath(sys_entry)
        parent = os.path.basename(os.path.dirname(real_sys))
        if parent in known_disks:
            return parent

    # Резервный разбор по префиксу имени (на случай необычных симлинков)
    for disk_name in sorted(known_disks.keys(), key=len, reverse=True):
        if base.startswith(disk_name):
            return disk_name
    return None


def collect_disk_partitions(known_disks):
    """Возвращает примонтированные разделы, сгруппированные по физическому диску."""
    grouped = {name: [] for name in known_disks}
    try:
        parts = psutil.disk_partitions(all=False)
    except Exception:
        return grouped

    seen_mounts = set()
    for part in parts:
        if part.mountpoint in seen_mounts:
            continue
        if part.fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay"):
            continue
        parent = resolve_partition_parent_disk(part.device, known_disks)
        if parent is None:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        seen_mounts.add(part.mountpoint)
        grouped[parent].append({
            "device": part.device,
            "mountpoint": part.mountpoint,
            "fstype": part.fstype,
            "used": usage.used,
            "free": usage.free,
            "total": usage.total,
            "percent": usage.percent,
        })

    for name in grouped:
        grouped[name].sort(key=lambda item: item["mountpoint"])
    return grouped


def collect_network_interfaces():
    """Возвращает все сетевые интерфейсы, кроме lo, с IP и состоянием."""
    try:
        io_map = psutil.net_io_counters(pernic=True) or {}
    except Exception:
        io_map = {}
    try:
        stats_map = psutil.net_if_stats() or {}
    except Exception:
        stats_map = {}
    try:
        addrs_map = psutil.net_if_addrs() or {}
    except Exception:
        addrs_map = {}

    names = sorted(n for n in (set(io_map.keys()) | set(stats_map.keys())) if n != "lo")
    info = {}
    for name in names:
        st = stats_map.get(name)
        io_obj = io_map.get(name)
        ipv4 = ""
        ipv6 = ""
        for addr in addrs_map.get(name, []):
            fam_name = getattr(addr.family, "name", "")
            if fam_name == "AF_INET" and not ipv4:
                ipv4 = addr.address
            elif fam_name == "AF_INET6" and not ipv6 and not addr.address.startswith("fe80"):
                ipv6 = addr.address.split("%", 1)[0]
        info[name] = {
            "name": name,
            "is_up": bool(st.isup) if st is not None else False,
            "speed_mbps": int(st.speed) if st is not None and st.speed else 0,
            "ip": ipv4 or ipv6 or "—",
            "bytes_recv": io_obj.bytes_recv if io_obj is not None else 0,
            "bytes_sent": io_obj.bytes_sent if io_obj is not None else 0,
        }
    return info


# ---------------------------------------------------------------------------
# Управление автозагрузкой (Openbox + XDG .desktop)
# ---------------------------------------------------------------------------


def is_critical_startup_item(name, command):
    haystack = f"{name} {command}".lower()
    return any(kw in haystack for kw in CRITICAL_STARTUP_KEYWORDS)


def is_system_startup_item(name, command, filename="", no_display=False):
    if no_display:
        return True
    if name.strip().lower() == "sleep":
        return True
    haystack = f"{name} {command} {filename}".lower()
    return any(kw in haystack for kw in SYSTEM_STARTUP_KEYWORDS)


def parse_desktop_file(path):
    """Безопасный построчный разбор .desktop без интерполяции % в Exec."""
    in_entry = False
    name = ""
    name_ru = ""
    exec_cmd = ""
    hidden = False
    no_display = False
    gnome_enabled = True

    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    in_entry = line == "[Desktop Entry]"
                    continue
                if not in_entry or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if key == "Name[ru]" and val:
                    name_ru = val
                elif key == "Name" and val:
                    name = val
                elif key == "Exec" and val:
                    exec_cmd = val
                elif key == "Hidden":
                    hidden = val.lower() == "true"
                elif key == "NoDisplay":
                    no_display = val.lower() == "true"
                elif key == "X-GNOME-Autostart-enabled":
                    gnome_enabled = val.lower() != "false"
    except OSError:
        return None

    display_name = name_ru or name or os.path.splitext(os.path.basename(path))[0]
    enabled = (not hidden) and gnome_enabled
    return {
        "name": display_name,
        "command": exec_cmd or "—",
        "enabled": enabled,
        "no_display": no_display,
    }


def _atomic_write_text(path, content, mode=None):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".yanger-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def set_desktop_autostart_enabled(source_path, user_override_path, enabled):
    """
    Включает/отключает .desktop запись:
    если запись из /etc/xdg/autostart, создаёт/обновляет копию в
    ~/.config/autostart с Hidden=true (или Hidden=false).
    """
    read_path = user_override_path if os.path.exists(user_override_path) else source_path
    with open(read_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.read().splitlines()

    hidden_value = "false" if enabled else "true"
    gnome_value = "true" if enabled else "false"
    out = []
    in_entry = False
    wrote_hidden = False
    wrote_gnome = False
    saw_entry = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_entry and not wrote_hidden:
                out.append(f"Hidden={hidden_value}")
                wrote_hidden = True
            in_entry = stripped == "[Desktop Entry]"
            if in_entry:
                saw_entry = True
            out.append(line)
            continue

        if in_entry and "=" in stripped and not stripped.startswith("#"):
            key = stripped.split("=", 1)[0].strip()
            if key == "Hidden":
                out.append(f"Hidden={hidden_value}")
                wrote_hidden = True
                continue
            if key == "X-GNOME-Autostart-enabled":
                out.append(f"X-GNOME-Autostart-enabled={gnome_value}")
                wrote_gnome = True
                continue
        out.append(line)

    if in_entry and not wrote_hidden:
        out.append(f"Hidden={hidden_value}")
    if not saw_entry:
        out.insert(0, "[Desktop Entry]")
        out.insert(1, f"Hidden={hidden_value}")

    mode = None
    try:
        mode = os.stat(read_path).st_mode & 0o777
    except OSError:
        mode = 0o644
    _atomic_write_text(user_override_path, "\n".join(out) + "\n", mode=mode)


def _looks_like_shell_command(text):
    """Отличает закомментированную команду в openbox/autostart от обычного комментария."""
    candidate = text.strip()
    if not candidate:
        return False
    if re.match(r"^[-=#*]{2,}", candidate):
        return False
    if candidate.endswith("&"):
        return True
    try:
        tokens = shlex.split(candidate)
    except ValueError:
        tokens = candidate.split()
    if not tokens:
        return False
    first = tokens[0]
    if first.startswith("/") or first.startswith("~/") or first.startswith("./"):
        return True
    # Игнорируем кириллические предложения и служебные слова документации
    if re.search(r"[А-Яа-яЁё]", first):
        return False
    low = first.lower().rstrip(":,.")
    if low in PROSE_WORDS:
        return False
    if low in OPENBOX_HINT_CMDS:
        return True
    if re.match(r"^[a-zA-Z0-9._-]+$", first) and shutil.which(first):
        return True
    return False


def _derive_openbox_item_name(command):
    """Выбирает понятное имя для строки команды openbox/autostart."""
    cleaned = command.strip().rstrip("&").strip()
    cleaned = re.sub(r"^\([^)]*sleep[^)]*&&\s*", "", cleaned).strip()
    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        tokens = cleaned.split()
    if not tokens:
        return cleaned[:36] or "Команда"
    for tok in tokens:
        if "=" in tok and not tok.startswith("-"):
            continue
        if tok in ("env", "eval", "nohup", "exec", "setsid"):
            continue
        if tok == "sleep":
            return "sleep"
        return os.path.basename(tok)
    return os.path.basename(tokens[0])


def load_startup_entries():
    """Собирает записи автозагрузки из openbox/autostart и XDG .desktop каталогов."""
    entries = []
    home = os.path.expanduser("~")
    user_desktop_dir = os.path.join(home, ".config", "autostart")
    sys_desktop_dir = "/etc/xdg/autostart"
    openbox_path = os.path.join(home, ".config", "openbox", "autostart")

    # 1. ~/.config/openbox/autostart
    if os.path.isfile(openbox_path):
        try:
            with open(openbox_path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.read().splitlines()
        except OSError:
            lines = []

        for idx, raw_line in enumerate(lines):
            stripped = raw_line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                # Пропускаем shebang
                if stripped.startswith("#!"):
                    continue
                body = stripped.lstrip("#").strip()
                if not _looks_like_shell_command(body):
                    continue
                ob_name = _derive_openbox_item_name(body)
                entries.append({
                    "id": f"ob:{idx}",
                    "kind": "openbox",
                    "name": ob_name,
                    "command": body,
                    "source": "openbox/autostart",
                    "enabled": False,
                    "is_system": is_system_startup_item(ob_name, body),
                    "path": openbox_path,
                    "user_path": openbox_path,
                    "line_idx": idx,
                    "orig_line": raw_line,
                })
            else:
                ob_name = _derive_openbox_item_name(stripped)
                entries.append({
                    "id": f"ob:{idx}",
                    "kind": "openbox",
                    "name": ob_name,
                    "command": stripped,
                    "source": "openbox/autostart",
                    "enabled": True,
                    "is_system": is_system_startup_item(ob_name, stripped),
                    "path": openbox_path,
                    "user_path": openbox_path,
                    "line_idx": idx,
                    "orig_line": raw_line,
                })

    # 2. XDG .desktop (с учётом приоритета ~/.config/autostart над /etc/xdg/autostart)
    sys_files = {}
    if os.path.isdir(sys_desktop_dir):
        try:
            for fname in sorted(os.listdir(sys_desktop_dir)):
                if fname.endswith(".desktop"):
                    sys_files[fname] = os.path.join(sys_desktop_dir, fname)
        except OSError:
            pass

    user_files = {}
    if os.path.isdir(user_desktop_dir):
        try:
            for fname in sorted(os.listdir(user_desktop_dir)):
                if fname.endswith(".desktop"):
                    user_files[fname] = os.path.join(user_desktop_dir, fname)
        except OSError:
            pass

    all_fnames = sorted(set(sys_files.keys()) | set(user_files.keys()))
    for fname in all_fnames:
        has_sys = fname in sys_files
        has_user = fname in user_files
        active_path = user_files[fname] if has_user else sys_files[fname]
        parsed = parse_desktop_file(active_path)
        if parsed is None:
            continue

        # Если пользовательская копия не содержит Exec, берём из системного файла
        command = parsed["command"]
        name = parsed["name"]
        no_display = bool(parsed.get("no_display", False))
        if has_sys and has_user:
            sys_parsed = parse_desktop_file(sys_files[fname])
            if sys_parsed is not None:
                if command == "—":
                    command = sys_parsed["command"]
                if name == os.path.splitext(fname)[0]:
                    name = sys_parsed["name"]
                no_display = no_display or bool(sys_parsed.get("no_display", False))
            source_label = "/etc/xdg/autostart (переопр.)"
        elif has_user:
            source_label = "~/.config/autostart"
        else:
            source_label = "/etc/xdg/autostart"

        entries.append({
            "id": f"desktop:{fname}",
            "kind": "desktop",
            "name": name,
            "command": command,
            "source": source_label,
            "enabled": parsed["enabled"],
            "is_system": is_system_startup_item(name, command, fname, no_display),
            "path": sys_files[fname] if has_sys else user_files[fname],
            "user_path": os.path.join(user_desktop_dir, fname),
            "line_idx": None,
            "orig_line": None,
        })

    return entries


def set_openbox_line_enabled(path, line_idx, expected_line, enabled):
    """Комментирует/раскомментирует строку в ~/.config/openbox/autostart с созданием .bak."""
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.read().splitlines()

    if line_idx < 0 or line_idx >= len(lines):
        raise IndexError("Файл autostart изменился; обновите список.")
    current = lines[line_idx]
    if expected_line is not None and current != expected_line:
        raise ValueError("Строка в autostart была изменена извне; обновите список.")

    # Резервная копия перед изменением
    backup_path = path + ".bak"
    shutil.copy2(path, backup_path)

    leading_ws_match = re.match(r"^(\s*)", current)
    indent = leading_ws_match.group(1) if leading_ws_match else ""
    body = current[len(indent):]

    if enabled:
        if body.startswith("#"):
            uncommented = body[1:]
            if uncommented.startswith(" "):
                uncommented = uncommented[1:]
            lines[line_idx] = indent + uncommented
    else:
        if not body.startswith("#"):
            lines[line_idx] = f"{indent}# {body}"

    mode = os.stat(path).st_mode & 0o777
    _atomic_write_text(path, "\n".join(lines) + "\n", mode=mode)
    return backup_path


# ---------------------------------------------------------------------------
# Сборщики метрик (строго по активной вкладке)
# ---------------------------------------------------------------------------


class MetricsCollector:
    """Собирает только данные нужной вкладки с поддержкой hotplug дисков и сети."""

    def __init__(self, cpu_info):
        self.cpu_info = cpu_info
        self._last_perf_time = None
        self._prev_disk_io = {}
        self._prev_net_io = {}
        self._last_block_sig = None
        self._cached_disks = {}
        # Первичная инициализация дельт CPU без блокировки
        psutil.cpu_percent(interval=None)
        # Прайминг process_iter._pmap для корректного первого cpu_percent
        for _ in psutil.process_iter(attrs=["pid", "cpu_percent"]):
            pass

    def collect_processes(self):
        logical = self.cpu_info["logical_cores"]
        rows = []
        for proc in psutil.process_iter(attrs=["pid", "name", "cpu_percent", "memory_info"]):
            info = proc.info
            pid = info.get("pid")
            if pid is None:
                continue
            name = info.get("name") or f"pid-{pid}"
            raw_cpu = info.get("cpu_percent")
            norm_cpu = min(100.0, max(0.0, (raw_cpu or 0.0) / logical))
            mem_info = info.get("memory_info")
            rss_mb = (mem_info.rss / (1024.0 * 1024.0)) if mem_info is not None else 0.0
            rows.append((pid, name, norm_cpu, rss_mb))
        return rows

    def collect_performance(self):
        now = time.monotonic()
        if self._last_perf_time is None:
            dt = UPDATE_INTERVAL_SEC
        else:
            dt = max(0.1, now - self._last_perf_time)
        self._last_perf_time = now

        cpu_pct = psutil.cpu_percent(interval=None)
        cpu_freq = None
        try:
            freq = psutil.cpu_freq()
            if freq and freq.current:
                cpu_freq = freq.current
        except Exception:
            cpu_freq = None

        try:
            load1, load5, _ = os.getloadavg()
        except OSError:
            load1, load5 = 0.0, 0.0

        vm = psutil.virtual_memory()
        ram_used = max(0, vm.total - vm.available)
        ram_pct = (ram_used / vm.total * 100.0) if vm.total > 0 else 0.0
        cached = getattr(vm, "cached", 0) or 0
        buffers = getattr(vm, "buffers", 0) or 0

        try:
            sw = psutil.swap_memory()
            swap_used = sw.used
            swap_total = sw.total
        except Exception:
            swap_used = 0
            swap_total = 0

        # Горячее определение физических дисков: lsblk -J запускаем только при смене состава
        try:
            cur_sig_items = []
            for dname in sorted(os.listdir("/sys/block")):
                if _should_skip_block(dname):
                    continue
                sz = _read_sysfs_text(os.path.join("/sys/block", dname, "size"))
                if sz and sz != "0":
                    cur_sig_items.append((dname, sz))
            block_sig = tuple(cur_sig_items)
        except OSError:
            block_sig = ()

        if block_sig != self._last_block_sig:
            self._cached_disks = scan_physical_disks(use_lsblk=True)
            self._last_block_sig = block_sig

        disks_meta = self._cached_disks
        partitions_map = collect_disk_partitions(disks_meta)

        try:
            per_disk_io = psutil.disk_io_counters(perdisk=True) or {}
        except Exception:
            per_disk_io = {}

        disk_metrics = {}
        active_disk_names = set(disks_meta.keys())
        for name, meta in disks_meta.items():
            cur = per_disk_io.get(name)
            prev = self._prev_disk_io.get(name)
            read_bps = 0.0
            write_bps = 0.0
            busy_pct = 0.0
            if cur is not None and prev is not None:
                dr = max(0, cur.read_bytes - prev.read_bytes)
                dw = max(0, cur.write_bytes - prev.write_bytes)
                read_bps = dr / dt
                write_bps = dw / dt
                cur_bt = getattr(cur, "busy_time", None)
                prev_bt = getattr(prev, "busy_time", None)
                if cur_bt is not None and prev_bt is not None:
                    busy_pct = min(100.0, max(0, cur_bt - prev_bt) / (dt * 10.0))
            if cur is not None:
                self._prev_disk_io[name] = cur
            disk_metrics[name] = {
                "meta": meta,
                "read_bps": read_bps,
                "write_bps": write_bps,
                "busy_pct": busy_pct,
                "partitions": partitions_map.get(name, []),
                "io_available": cur is not None,
            }

        for dead in [k for k in self._prev_disk_io if k not in active_disk_names]:
            self._prev_disk_io.pop(dead, None)

        # Все сетевые интерфейсы, кроме lo (включая hotplug USB-адаптеров и VPN)
        net_info = collect_network_interfaces()
        net_metrics = {}
        for name, info in net_info.items():
            cur_rx = info["bytes_recv"]
            cur_tx = info["bytes_sent"]
            prev = self._prev_net_io.get(name)
            rx_bps = 0.0
            tx_bps = 0.0
            if prev is not None:
                rx_bps = max(0, cur_rx - prev[0]) / dt
                tx_bps = max(0, cur_tx - prev[1]) / dt
            self._prev_net_io[name] = (cur_rx, cur_tx)
            net_metrics[name] = {
                "info": info,
                "rx_bps": rx_bps,
                "tx_bps": tx_bps,
            }

        for dead in [k for k in self._prev_net_io if k not in net_info]:
            self._prev_net_io.pop(dead, None)

        return {
            "cpu_pct": cpu_pct,
            "cpu_freq": cpu_freq,
            "load1": load1,
            "load5": load5,
            "ram_used": ram_used,
            "ram_available": vm.available,
            "ram_total": vm.total,
            "ram_pct": ram_pct,
            "ram_cached": cached,
            "ram_buffers": buffers,
            "swap_used": swap_used,
            "swap_total": swap_total,
            "disks": disk_metrics,
            "nets": net_metrics,
        }


# ---------------------------------------------------------------------------
# Лёгкие графики на Cairo
# ---------------------------------------------------------------------------


def compute_scale_max(values1, values2=None, fixed_max=None):
    if fixed_max is not None:
        return fixed_max
    peak = max(values1) if values1 else 0.0
    if values2:
        peak = max(peak, max(values2))
    if peak <= 1.0:
        return 1024.0 * 100.0
    if peak < 1024.0 * 1024.0:
        kb = peak / 1024.0
        for step in (64, 128, 256, 512, 1024):
            if kb <= step:
                return step * 1024.0
    mb = peak / (1024.0 * 1024.0)
    for step in (2, 5, 10, 20, 50, 100, 200, 500, 1000):
        if mb <= step:
            return step * 1024.0 * 1024.0
    return peak * 1.2


class CairoSparkline(Gtk.DrawingArea):
    """Миниатюрный график для левого списка ресурсов."""

    def __init__(self, color_rgb, fixed_max=100.0):
        super().__init__()
        self._color = color_rgb
        self._fixed_max = fixed_max
        self._series = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
        self.set_size_request(56, 30)
        self.connect("draw", self._on_draw)

    def set_data(self, values, color_rgb=None, fixed_max=None):
        self._series = values
        if color_rgb is not None:
            self._color = color_rgb
        self._fixed_max = fixed_max

    def _on_draw(self, _widget, cr):
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        if w < 10 or h < 10:
            return False

        cr.rectangle(0.5, 0.5, w - 1, h - 1)
        cr.set_source_rgb(0.11, 0.11, 0.11)
        cr.fill()

        vmax = compute_scale_max(self._series, None, self._fixed_max)
        r, g, b = self._color
        n = len(self._series)
        if n >= 2:
            step_x = (w - 2.0) / float(HISTORY_LEN - 1)
            start_x = (w - 1.0) - (n - 1) * step_x
            cr.new_path()
            for i, v in enumerate(self._series):
                px = start_x + i * step_x
                ratio = min(1.0, max(0.0, v / vmax))
                py = (h - 2.0) - ratio * (h - 4.0)
                if i == 0:
                    cr.move_to(px, h - 1.0)
                    cr.line_to(px, py)
                else:
                    cr.line_to(px, py)
            cr.line_to(w - 1.0, h - 1.0)
            cr.close_path()
            cr.set_source_rgba(r, g, b, 0.22)
            cr.fill()

            cr.new_path()
            for i, v in enumerate(self._series):
                px = start_x + i * step_x
                ratio = min(1.0, max(0.0, v / vmax))
                py = (h - 2.0) - ratio * (h - 4.0)
                if i == 0:
                    cr.move_to(px, py)
                else:
                    cr.line_to(px, py)
            cr.set_source_rgba(r, g, b, 0.95)
            cr.set_line_width(1.25)
            cr.stroke()

        cr.rectangle(0.5, 0.5, w - 1, h - 1)
        cr.set_source_rgba(r, g, b, 0.45)
        cr.set_line_width(1.0)
        cr.stroke()
        return False


class CairoGraph(Gtk.DrawingArea):
    """Основной плоский 60-секундный график производительности на Cairo."""

    def __init__(self):
        super().__init__()
        self._color = (0.376, 0.804, 1.0)
        self._secondary_color = None
        self._fixed_max = 100.0
        self._unit = "%"
        self._data = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
        self._data2 = None
        self.set_size_request(280, 210)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.connect("draw", self._on_draw)

    def configure(self, color_rgb, data, fixed_max=100.0, unit="%", secondary_rgb=None, data2=None):
        self._color = color_rgb
        self._data = data
        self._fixed_max = fixed_max
        self._unit = unit
        self._secondary_color = secondary_rgb
        self._data2 = data2
        self.queue_draw()

    def _format_top_label(self, vmax):
        if self._unit == "%":
            return f"{int(vmax)}%"
        if vmax >= 1024.0 * 1024.0:
            return f"{vmax / (1024.0 * 1024.0):.0f} МБ/с"
        return f"{vmax / 1024.0:.0f} КБ/с"

    def _draw_series(self, cr, values, rgb, vmax, x0, y0, gw, gh, fill_alpha):
        n = len(values)
        if n < 2:
            return
        step_x = gw / float(HISTORY_LEN - 1)
        start_x = x0 + gw - (n - 1) * step_x
        r, g, b = rgb

        cr.new_path()
        for i, v in enumerate(values):
            px = start_x + i * step_x
            ratio = min(1.0, max(0.0, v / vmax))
            py = y0 + gh - ratio * gh
            if i == 0:
                cr.move_to(px, y0 + gh)
                cr.line_to(px, py)
            else:
                cr.line_to(px, py)
        cr.line_to(x0 + gw, y0 + gh)
        cr.close_path()
        cr.set_source_rgba(r, g, b, fill_alpha)
        cr.fill()

        cr.new_path()
        for i, v in enumerate(values):
            px = start_x + i * step_x
            ratio = min(1.0, max(0.0, v / vmax))
            py = y0 + gh - ratio * gh
            if i == 0:
                cr.move_to(px, py)
            else:
                cr.line_to(px, py)
        cr.set_source_rgba(r, g, b, 0.96)
        cr.set_line_width(1.8)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.stroke()

    def _on_draw(self, _widget, cr):
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        if w < 24 or h < 24:
            return False

        x0 = 4.5
        y0 = 4.5
        gw = max(10.0, w - 9.0)
        gh = max(10.0, h - 24.0)

        cr.rectangle(x0, y0, gw, gh)
        cr.set_source_rgb(0.105, 0.105, 0.105)
        cr.fill()

        cr.set_line_width(1.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.06)
        for i in range(1, 4):
            gy = int(y0 + gh * (i / 4.0)) + 0.5
            cr.move_to(x0, gy)
            cr.line_to(x0 + gw, gy)
        for i in range(1, 6):
            gx = int(x0 + gw * (i / 6.0)) + 0.5
            cr.move_to(gx, y0)
            cr.line_to(gx, y0 + gh)
        cr.stroke()

        vmax = compute_scale_max(self._data, self._data2, self._fixed_max)
        if self._data2 is not None and self._secondary_color is not None:
            self._draw_series(cr, self._data2, self._secondary_color, vmax, x0, y0, gw, gh, 0.11)
        self._draw_series(cr, self._data, self._color, vmax, x0, y0, gw, gh, 0.18)

        cr.rectangle(x0, y0, gw, gh)
        cr.set_source_rgba(self._color[0], self._color[1], self._color[2], 0.48)
        cr.set_line_width(1.0)
        cr.stroke()

        cr.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(10.5)
        cr.set_source_rgba(0.70, 0.70, 0.70, 0.95)

        cr.move_to(x0 + 6, y0 + 14)
        cr.show_text(self._format_top_label(vmax))

        base_y = y0 + gh + 15
        cr.move_to(x0, base_y)
        cr.show_text(f"{HISTORY_SECONDS} с")

        zero_text = "0"
        ext = cr.text_extents(zero_text)
        cr.move_to(x0 + gw - ext.width, base_y)
        cr.show_text(zero_text)
        return False


# ---------------------------------------------------------------------------
# Главное окно приложения
# ---------------------------------------------------------------------------


COLOR_CPU = (0.376, 0.804, 1.0)
COLOR_RAM = (0.773, 0.541, 0.976)
COLOR_DISK = (0.424, 0.796, 0.373)
COLOR_DISK_WRITE = (0.24, 0.55, 0.42)
COLOR_NET = (0.949, 0.655, 0.294)
COLOR_NET_TX = (0.68, 0.43, 0.22)


class YangerTaskManager(Gtk.Window):
    def __init__(self):
        super().__init__(title=APP_TITLE)
        self.set_default_size(1020, 640)
        self.set_size_request(740, 480)
        self.set_icon_name("utilities-system-monitor")
        self.connect("destroy", self._on_destroy)
        self.connect("key-press-event", self._on_key_press)
        self.connect("window-state-event", self._on_window_state)

        self._apply_theme()

        self._cpu_info = detect_cpu_info()
        self._collector = MetricsCollector(self._cpu_info)

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._paused = False
        self._iconified = False
        self._active_tab = "processes"
        self._tab_gen = 0

        # Состояние процессов
        self._search_text = ""
        self._sort_col = "cpu"
        self._sort_desc = True
        self._raw_processes = []

        # Состояние производительности (динамические истории по каждому диску/сети)
        self._selected_resource = "cpu"
        self._hist_cpu = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
        self._hist_ram = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
        self._hist_disks = {}  # name -> (read_deque, write_deque)
        self._hist_nets = {}   # name -> (rx_deque, tx_deque)
        self._rail_widgets = {}  # resource_id -> (btn, spark, lbl_sub)
        self._last_perf = None

        # Состояние автозагрузки
        self._startup_entries = []

        self._build_ui()

        self._worker = threading.Thread(target=self._poll_loop, daemon=True)
        self._worker.start()

    def _apply_theme(self):
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.set_property("gtk-application-prefer-dark-theme", True)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.add(root)

        # Левая навигация
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar.set_size_request(196, -1)
        sidebar.get_style_context().add_class("sidebar")
        sidebar.set_border_width(12)
        root.pack_start(sidebar, False, False, 0)

        brand_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        brand_box.set_margin_bottom(14)
        brand_box.set_margin_start(4)
        lbl_brand = Gtk.Label(label="YangerOS")
        lbl_brand.set_xalign(0.0)
        lbl_brand.get_style_context().add_class("brand-title")
        lbl_sub = Gtk.Label(label="Диспетчер задач")
        lbl_sub.set_xalign(0.0)
        lbl_sub.get_style_context().add_class("brand-sub")
        brand_box.pack_start(lbl_brand, False, False, 0)
        brand_box.pack_start(lbl_sub, False, False, 0)
        sidebar.pack_start(brand_box, False, False, 0)

        self._nav_buttons = {}
        for tab_id, label in (
            ("processes", "Процессы"),
            ("performance", "Производительность"),
            ("startup", "Автозагрузка"),
        ):
            btn = Gtk.Button(label=label)
            btn.get_child().set_xalign(0.0)
            btn.get_style_context().add_class("nav-btn")
            if tab_id == "processes":
                btn.get_style_context().add_class("active")
            btn.connect("clicked", self._on_switch_tab, tab_id)
            sidebar.pack_start(btn, False, False, 0)
            self._nav_buttons[tab_id] = btn

        sidebar.pack_start(Gtk.Box(), True, True, 0)

        total_ram = format_bytes_size(psutil.virtual_memory().total)
        lbl_hw = Gtk.Label(
            label=f"Ядер/потоков: {self._cpu_info['physical_cores']}/{self._cpu_info['logical_cores']}\n"
                  f"ОЗУ: {total_ram}\n"
                  f"Интервал: {int(UPDATE_INTERVAL_SEC)} с"
        )
        lbl_hw.set_xalign(0.0)
        lbl_hw.set_margin_start(4)
        lbl_hw.get_style_context().add_class("brand-sub")
        sidebar.pack_start(lbl_hw, False, False, 0)

        # Правая рабочая область
        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.pack_start(right_col, True, True, 0)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
        right_col.pack_start(self._stack, True, True, 0)

        self._stack.add_named(self._build_processes_page(), "processes")
        self._stack.add_named(self._build_performance_page(), "performance")
        self._stack.add_named(self._build_startup_page(), "startup")

        # Нижняя строка состояния
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        status_bar.get_style_context().add_class("status-bar")
        status_bar.set_border_width(6)
        status_bar.set_margin_start(12)
        status_bar.set_margin_end(12)

        self._lbl_status_left = Gtk.Label(label="Ожидание данных…")
        self._lbl_status_left.set_xalign(0.0)
        self._lbl_status_left.get_style_context().add_class("status-text")
        status_bar.pack_start(self._lbl_status_left, True, True, 0)

        self._lbl_status_right = Gtk.Label(label=f"Обновление: {int(UPDATE_INTERVAL_SEC)} с")
        self._lbl_status_right.set_xalign(1.0)
        self._lbl_status_right.get_style_context().add_class("status-text")
        status_bar.pack_end(self._lbl_status_right, False, False, 0)

        right_col.pack_end(status_bar, False, False, 0)

    # ------------------------------------------------------------------
    # Вкладка 1: Процессы
    # ------------------------------------------------------------------

    def _build_processes_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_border_width(16)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = Gtk.Label(label="Процессы")
        title.set_xalign(0.0)
        title.get_style_context().add_class("page-title")
        header.pack_start(title, False, False, 0)

        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_placeholder_text("Поиск по имени или PID…")
        self._search_entry.set_width_chars(24)
        self._search_entry.get_style_context().add_class("search-entry")
        self._search_entry.connect("search-changed", self._on_search_changed)
        header.pack_end(self._search_entry, False, False, 0)

        self._btn_pause_proc = Gtk.ToggleButton(label="Пауза")
        self._btn_pause_proc.get_style_context().add_class("flat-btn")
        self._btn_pause_proc.connect("toggled", self._on_pause_toggled)
        header.pack_end(self._btn_pause_proc, False, False, 0)

        self._btn_kill = Gtk.Button(label="Завершить задачу")
        self._btn_kill.get_style_context().add_class("danger-btn")
        self._btn_kill.set_sensitive(False)
        self._btn_kill.connect("clicked", self._on_end_task_clicked, signal.SIGTERM)
        header.pack_end(self._btn_kill, False, False, 0)

        page.pack_start(header, False, False, 0)

        table_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        table_frame.get_style_context().add_class("table-wrap")

        self._proc_store = Gtk.ListStore(str, str, str, str, object, str)
        self._proc_tree = Gtk.TreeView(model=self._proc_store)
        self._proc_tree.set_fixed_height_mode(True)
        self._proc_tree.set_headers_clickable(True)
        self._proc_tree.set_enable_search(False)
        self._proc_tree.set_grid_lines(Gtk.TreeViewGridLines.HORIZONTAL)
        self._proc_tree.connect("button-press-event", self._on_proc_tree_button_press)

        sel = self._proc_tree.get_selection()
        sel.set_mode(Gtk.SelectionMode.SINGLE)
        sel.connect("changed", self._on_proc_selection_changed)

        self._proc_columns = {}
        col_specs = [
            ("name", "Имя", 1, 360, 0.0, True),
            ("pid", "PID", 0, 96, 1.0, False),
            ("cpu", "ЦП, %", 2, 108, 1.0, False),
            ("mem", "Память, МБ", 3, 136, 1.0, False),
        ]
        for key, label, model_idx, width, xalign, expand in col_specs:
            renderer = Gtk.CellRendererText()
            renderer.set_property("xalign", xalign)
            renderer.set_property("xpad", 10)
            renderer.set_property("ypad", 5)
            if key == "name":
                renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            else:
                renderer.set_property("font", "DejaVu Sans Mono 9.5")

            col = Gtk.TreeViewColumn(label, renderer, text=model_idx)
            col.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            col.set_fixed_width(width)
            col.set_min_width(72)
            col.set_resizable(True)
            col.set_expand(expand)
            col.set_alignment(xalign)
            col.set_clickable(True)
            col.connect("clicked", self._on_sort_column, key)
            self._proc_tree.append_column(col)
            self._proc_columns[key] = col

        self._update_sort_indicators()

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.add(self._proc_tree)
        table_frame.pack_start(scrolled, True, True, 0)
        page.pack_start(table_frame, True, True, 0)
        return page

    # ------------------------------------------------------------------
    # Вкладка 2: Производительность (динамические диски и интерфейсы)
    # ------------------------------------------------------------------

    def _build_performance_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_border_width(16)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = Gtk.Label(label="Производительность")
        title.set_xalign(0.0)
        title.get_style_context().add_class("page-title")
        header.pack_start(title, False, False, 0)

        subtitle = Gtk.Label(label=f"История за последние {HISTORY_SECONDS} секунд")
        subtitle.set_xalign(0.0)
        subtitle.set_margin_top(4)
        subtitle.get_style_context().add_class("muted-text")
        header.pack_start(subtitle, False, False, 8)

        self._btn_pause_perf = Gtk.ToggleButton(label="Пауза")
        self._btn_pause_perf.get_style_context().add_class("flat-btn")
        self._btn_pause_perf.connect("toggled", self._on_pause_toggled)
        header.pack_end(self._btn_pause_perf, False, False, 0)

        page.pack_start(header, False, False, 0)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        page.pack_start(body, True, True, 0)

        # Левый прокручиваемый список ресурсов (ЦП, Память, каждый диск, каждая сеть)
        rail_frame = Gtk.ScrolledWindow()
        rail_frame.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        rail_frame.set_size_request(242, -1)
        rail_frame.get_style_context().add_class("perf-rail")

        self._rail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._rail_box.set_border_width(6)
        rail_frame.add(self._rail_box)
        body.pack_start(rail_frame, False, False, 0)

        # Правая детальная панель с большим Cairo-графиком
        detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        detail.get_style_context().add_class("perf-card")
        detail.set_border_width(14)
        body.pack_start(detail, True, True, 0)

        detail_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        left_titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._lbl_detail_title = Gtk.Label(label="ЦП")
        self._lbl_detail_title.set_xalign(0.0)
        self._lbl_detail_title.get_style_context().add_class("page-title")
        self._lbl_detail_sub = Gtk.Label(label=self._cpu_info["model"])
        self._lbl_detail_sub.set_xalign(0.0)
        self._lbl_detail_sub.set_ellipsize(Pango.EllipsizeMode.END)
        self._lbl_detail_sub.get_style_context().add_class("detail-sub")
        left_titles.pack_start(self._lbl_detail_title, False, False, 0)
        left_titles.pack_start(self._lbl_detail_sub, False, False, 0)
        detail_top.pack_start(left_titles, True, True, 0)

        self._lbl_detail_val = Gtk.Label(label="—")
        self._lbl_detail_val.set_xalign(1.0)
        self._lbl_detail_val.get_style_context().add_class("detail-value")
        detail_top.pack_end(self._lbl_detail_val, False, False, 0)
        detail.pack_start(detail_top, False, False, 0)

        self._detail_graph = CairoGraph()
        detail.pack_start(self._detail_graph, True, True, 0)

        self._lbl_detail_legend = Gtk.Label(label="")
        self._lbl_detail_legend.set_xalign(0.0)
        self._lbl_detail_legend.get_style_context().add_class("muted-text")
        detail.pack_start(self._lbl_detail_legend, False, False, 0)

        # Сетка показателей под графиком
        self._stats_grid = Gtk.Grid()
        self._stats_grid.set_row_spacing(6)
        self._stats_grid.set_column_spacing(22)
        detail.pack_start(self._stats_grid, False, False, 2)

        # Таблица примонтированных разделов (отображается для выбранного диска)
        self._part_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        lbl_parts = Gtk.Label(label="Примонтированные разделы")
        lbl_parts.set_xalign(0.0)
        lbl_parts.get_style_context().add_class("section-title")
        self._part_box.pack_start(lbl_parts, False, False, 0)

        part_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        part_wrap.get_style_context().add_class("table-wrap")
        self._part_store = Gtk.ListStore(str, str, str, str, str)
        self._part_tree = Gtk.TreeView(model=self._part_store)
        self._part_tree.set_fixed_height_mode(True)
        self._part_tree.set_grid_lines(Gtk.TreeViewGridLines.HORIZONTAL)
        for idx, (col_title, width, xalign, expand) in enumerate((
            ("Точка монтирования", 180, 0.0, True),
            ("ФС", 76, 0.0, False),
            ("Занято", 104, 1.0, False),
            ("Свободно", 104, 1.0, False),
            ("Всего", 104, 1.0, False),
        )):
            rend = Gtk.CellRendererText()
            rend.set_property("xalign", xalign)
            rend.set_property("xpad", 8)
            rend.set_property("ypad", 4)
            if idx == 0:
                rend.set_property("ellipsize", Pango.EllipsizeMode.END)
            else:
                rend.set_property("font", "DejaVu Sans Mono 9")
            col = Gtk.TreeViewColumn(col_title, rend, text=idx)
            col.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            col.set_fixed_width(width)
            col.set_min_width(60)
            col.set_expand(expand)
            col.set_alignment(xalign)
            self._part_tree.append_column(col)

        part_scroll = Gtk.ScrolledWindow()
        part_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        part_scroll.set_min_content_height(92)
        part_scroll.set_max_content_height(132)
        part_scroll.add(self._part_tree)
        part_wrap.pack_start(part_scroll, True, True, 0)
        self._part_box.pack_start(part_wrap, False, False, 0)
        self._part_box.show_all()
        self._part_box.set_no_show_all(True)
        self._part_box.hide()
        detail.pack_start(self._part_box, False, False, 0)

        return page

    def _ensure_rail_item(self, res_id, title, color_rgb, fixed_max=100.0):
        existing = self._rail_widgets.get(res_id)
        if existing is not None:
            btn, spark, lbl_title, lbl_sub = existing
            lbl_title.set_text(title)
            return btn, spark, lbl_sub

        btn = Gtk.Button()
        btn.get_style_context().add_class("res-btn")
        btn.connect("clicked", self._on_select_resource, res_id)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        spark = CairoSparkline(color_rgb, fixed_max=fixed_max)
        row.pack_start(spark, False, False, 0)

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        lbl_title = Gtk.Label(label=title)
        lbl_title.set_xalign(0.0)
        lbl_title.set_ellipsize(Pango.EllipsizeMode.END)
        lbl_title.get_style_context().add_class("res-name")

        lbl_sub = Gtk.Label(label="—")
        lbl_sub.set_xalign(0.0)
        lbl_sub.set_ellipsize(Pango.EllipsizeMode.END)
        lbl_sub.get_style_context().add_class("res-sub")

        texts.pack_start(lbl_title, False, False, 0)
        texts.pack_start(lbl_sub, False, False, 0)
        row.pack_start(texts, True, True, 0)

        btn.add(row)
        btn.show_all()
        self._rail_box.pack_start(btn, False, False, 0)
        self._rail_widgets[res_id] = (btn, spark, lbl_title, lbl_sub)
        return btn, spark, lbl_sub

    def _sync_perf_rail(self, snap):
        desired_ids = ["cpu", "ram"]
        disk_names = sorted(snap["disks"].keys())
        net_names = sorted(snap["nets"].keys())
        for d in disk_names:
            desired_ids.append(f"disk:{d}")
        for n in net_names:
            desired_ids.append(f"net:{n}")

        # Удаляем отключённые флешки/интерфейсы без перезапуска
        for rid in list(self._rail_widgets.keys()):
            if rid not in desired_ids:
                btn, _sp, _lt, _ls = self._rail_widgets.pop(rid)
                self._rail_box.remove(btn)
                btn.destroy()
                if rid.startswith("disk:"):
                    self._hist_disks.pop(rid[5:], None)
                elif rid.startswith("net:"):
                    self._hist_nets.pop(rid[4:], None)

        if self._selected_resource not in desired_ids:
            self._selected_resource = "cpu"

        # ЦП
        _b, sp_cpu, sub_cpu = self._ensure_rail_item("cpu", "ЦП", COLOR_CPU, 100.0)
        sp_cpu.set_data(self._hist_cpu, COLOR_CPU, 100.0)
        sp_cpu.queue_draw()
        freq_txt = f" · {snap['cpu_freq'] / 1000.0:.2f} ГГц" if snap["cpu_freq"] else ""
        sub_cpu.set_text(f"{snap['cpu_pct']:.0f}%{freq_txt}")

        # Память
        _b, sp_ram, sub_ram = self._ensure_rail_item("ram", "Память", COLOR_RAM, 100.0)
        sp_ram.set_data(self._hist_ram, COLOR_RAM, 100.0)
        sp_ram.queue_draw()
        sub_ram.set_text(
            f"{format_bytes_size(snap['ram_used'])} / {format_bytes_size(snap['ram_total'])}"
        )

        # Физические диски
        for d in disk_names:
            dinfo = snap["disks"][d]
            meta = dinfo["meta"]
            tag = " (USB)" if meta.get("removable") else ""
            title = f"Диск {d}{tag}"
            rid = f"disk:{d}"
            r_hist, _w_hist = self._hist_disks[d]
            _b, sp_d, sub_d = self._ensure_rail_item(rid, title, COLOR_DISK, None)
            sp_d.set_data(r_hist, COLOR_DISK, None)
            sp_d.queue_draw()
            total_bps = dinfo["read_bps"] + dinfo["write_bps"]
            sub_d.set_text(f"{format_bytes_rate(total_bps)} · {dinfo['busy_pct']:.0f}%")

        # Сетевые интерфейсы (кроме lo)
        for n in net_names:
            ninfo = snap["nets"][n]
            rid = f"net:{n}"
            rx_hist, _tx_hist = self._hist_nets[n]
            _b, sp_n, sub_n = self._ensure_rail_item(rid, f"Сеть {n}", COLOR_NET, None)
            sp_n.set_data(rx_hist, COLOR_NET, None)
            sp_n.queue_draw()
            state_txt = format_bytes_rate(ninfo["rx_bps"] + ninfo["tx_bps"]) if ninfo["info"]["is_up"] else "Отключён"
            sub_n.set_text(state_txt)

        # Активное выделение и порядок элементов
        for pos, rid in enumerate(desired_ids):
            btn = self._rail_widgets[rid][0]
            self._rail_box.reorder_child(btn, pos)
            ctx = btn.get_style_context()
            if rid == self._selected_resource:
                ctx.add_class("active")
            else:
                ctx.remove_class("active")

    def _set_stats_grid(self, pairs):
        for child in self._stats_grid.get_children():
            self._stats_grid.remove(child)
        cols = 3
        for idx, (lbl_txt, val_txt) in enumerate(pairs):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            lbl = Gtk.Label(label=lbl_txt)
            lbl.set_xalign(0.0)
            lbl.get_style_context().add_class("stat-label")
            val = Gtk.Label(label=val_txt)
            val.set_xalign(0.0)
            val.set_ellipsize(Pango.EllipsizeMode.END)
            val.get_style_context().add_class("stat-value")
            box.pack_start(lbl, False, False, 0)
            box.pack_start(val, False, False, 0)
            self._stats_grid.attach(box, idx % cols, idx // cols, 1, 1)
        self._stats_grid.show_all()

    def _render_selected_resource(self):
        snap = self._last_perf
        if snap is None:
            return
        rid = self._selected_resource

        if rid == "cpu":
            self._part_box.hide()
            self._lbl_detail_title.set_text("ЦП")
            self._lbl_detail_sub.set_text(self._cpu_info["model"])
            self._lbl_detail_val.set_text(f"{snap['cpu_pct']:.1f}%")
            self._lbl_detail_legend.set_text("")
            self._detail_graph.configure(COLOR_CPU, self._hist_cpu, fixed_max=100.0, unit="%")
            freq = f"{snap['cpu_freq'] / 1000.0:.2f} ГГц" if snap["cpu_freq"] else "Н/Д"
            self._set_stats_grid([
                ("Ядра / потоки", f"{self._cpu_info['physical_cores']} / {self._cpu_info['logical_cores']}"),
                ("Текущая частота", freq),
                ("Нагрузка (1 / 5 мин)", f"{snap['load1']:.2f} / {snap['load5']:.2f}"),
            ])
            return

        if rid == "ram":
            self._part_box.hide()
            self._lbl_detail_title.set_text("Память")
            self._lbl_detail_sub.set_text(f"Всего установлено: {format_bytes_size(snap['ram_total'])}")
            self._lbl_detail_val.set_text(f"{snap['ram_pct']:.1f}%")
            self._lbl_detail_legend.set_text("")
            self._detail_graph.configure(COLOR_RAM, self._hist_ram, fixed_max=100.0, unit="%")
            swap_txt = (
                f"{format_bytes_size(snap['swap_used'])} / {format_bytes_size(snap['swap_total'])}"
                if snap["swap_total"] > 0
                else "Не используется"
            )
            self._set_stats_grid([
                ("Используется", format_bytes_size(snap["ram_used"])),
                ("Доступно", format_bytes_size(snap["ram_available"])),
                ("Кэш / буферы", f"{format_bytes_size(snap['ram_cached'])} / {format_bytes_size(snap['ram_buffers'])}"),
                ("Подкачка (Swap)", swap_txt),
            ])
            return

        if rid.startswith("disk:"):
            dname = rid[5:]
            dinfo = snap["disks"].get(dname)
            if dinfo is None:
                return
            meta = dinfo["meta"]
            r_hist, w_hist = self._hist_disks[dname]
            tag_parts = [meta["model"], format_bytes_size(meta["size"])]
            if meta.get("transport"):
                tag_parts.append(meta["transport"])
            elif meta.get("removable"):
                tag_parts.append("Съёмный")

            self._lbl_detail_title.set_text(f"Диск ({dname})")
            self._lbl_detail_sub.set_text(" · ".join(tag_parts))
            self._lbl_detail_val.set_text(
                format_bytes_rate(dinfo["read_bps"] + dinfo["write_bps"])
                if dinfo["io_available"]
                else "Н/Д"
            )
            self._lbl_detail_legend.set_text("Светло-зелёный: чтение · Тёмно-зелёный: запись")
            self._detail_graph.configure(
                COLOR_DISK,
                r_hist,
                fixed_max=None,
                unit="rate",
                secondary_rgb=COLOR_DISK_WRITE,
                data2=w_hist,
            )
            self._set_stats_grid([
                ("Чтение", format_bytes_rate(dinfo["read_bps"])),
                ("Запись", format_bytes_rate(dinfo["write_bps"])),
                ("Активность", f"{dinfo['busy_pct']:.0f}%"),
            ])

            # Обновляем таблицу разделов на месте
            parts = dinfo["partitions"]
            it = self._part_store.get_iter_first()
            for part in parts:
                row_vals = (
                    part["mountpoint"],
                    part["fstype"],
                    f"{format_bytes_size(part['used'])} ({part['percent']:.0f}%)",
                    format_bytes_size(part["free"]),
                    format_bytes_size(part["total"]),
                )
                if it is not None:
                    self._part_store.set(it, 0, row_vals[0], 1, row_vals[1], 2, row_vals[2], 3, row_vals[3], 4, row_vals[4])
                    it = self._part_store.iter_next(it)
                else:
                    self._part_store.append(row_vals)
            while it is not None:
                nxt = self._part_store.iter_next(it)
                self._part_store.remove(it)
                it = nxt

            if parts:
                self._part_box.show()
            else:
                self._part_box.hide()
            return

        if rid.startswith("net:"):
            nname = rid[4:]
            ninfo = snap["nets"].get(nname)
            if ninfo is None:
                return
            meta = ninfo["info"]
            rx_hist, tx_hist = self._hist_nets[nname]
            status_txt = "Подключён" if meta["is_up"] else "Отключён"
            speed_txt = f"{meta['speed_mbps']} Мбит/с" if meta["speed_mbps"] > 0 else "—"

            self._part_box.hide()
            self._lbl_detail_title.set_text(f"Сеть ({nname})")
            self._lbl_detail_sub.set_text(f"{status_txt} · IP: {meta['ip']}")
            self._lbl_detail_val.set_text(format_bytes_rate(ninfo["rx_bps"] + ninfo["tx_bps"]))
            self._lbl_detail_legend.set_text("Ярко-янтарный: приём (RX) · Тёмный: отдача (TX)")
            self._detail_graph.configure(
                COLOR_NET,
                rx_hist,
                fixed_max=None,
                unit="rate",
                secondary_rgb=COLOR_NET_TX,
                data2=tx_hist,
            )
            self._set_stats_grid([
                ("Приём", format_bytes_rate(ninfo["rx_bps"])),
                ("Отдача", format_bytes_rate(ninfo["tx_bps"])),
                ("Скорость канала", speed_txt),
                ("Всего принято", format_bytes_size(meta["bytes_recv"])),
                ("Всего отправлено", format_bytes_size(meta["bytes_sent"])),
            ])

    def _on_select_resource(self, _btn, res_id):
        self._selected_resource = res_id
        for rid, (btn, _sp, _lt, _ls) in self._rail_widgets.items():
            ctx = btn.get_style_context()
            if rid == res_id:
                ctx.add_class("active")
            else:
                ctx.remove_class("active")
        self._render_selected_resource()

    # ------------------------------------------------------------------
    # Вкладка 3: Автозагрузка
    # ------------------------------------------------------------------

    def _build_startup_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_border_width(16)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = Gtk.Label(label="Автозагрузка")
        title.set_xalign(0.0)
        title.get_style_context().add_class("page-title")
        header.pack_start(title, False, False, 0)

        self._btn_startup_refresh = Gtk.Button(label="Обновить")
        self._btn_startup_refresh.get_style_context().add_class("flat-btn")
        self._btn_startup_refresh.connect("clicked", lambda _b: self._refresh_startup())
        header.pack_end(self._btn_startup_refresh, False, False, 0)

        self._btn_startup_toggle = Gtk.Button(label="Отключить")
        self._btn_startup_toggle.get_style_context().add_class("flat-btn")
        self._btn_startup_toggle.set_sensitive(False)
        self._btn_startup_toggle.connect("clicked", self._on_startup_toggle_clicked)
        header.pack_end(self._btn_startup_toggle, False, False, 0)

        self._show_system_startup = False
        self._chk_startup_system = Gtk.CheckButton(label="Системные")
        self._chk_startup_system.set_active(False)
        self._chk_startup_system.connect("toggled", self._on_startup_system_toggled)
        header.pack_end(self._chk_startup_system, False, False, 4)

        page.pack_start(header, False, False, 0)

        hint = Gtk.Label(
            label="Источники: ~/.config/openbox/autostart (резервная копия .bak), "
                  "~/.config/autostart и /etc/xdg/autostart (копия с Hidden=true)."
        )
        hint.set_xalign(0.0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("muted-text")
        page.pack_start(hint, False, False, 0)

        table_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        table_frame.get_style_context().add_class("table-wrap")

        # Колонки: (id, name, command, source, status)
        self._startup_store = Gtk.ListStore(str, str, str, str, str)
        self._startup_tree = Gtk.TreeView(model=self._startup_store)
        self._startup_tree.set_fixed_height_mode(True)
        self._startup_tree.set_grid_lines(Gtk.TreeViewGridLines.HORIZONTAL)
        self._startup_tree.connect("row-activated", lambda *_a: self._on_startup_toggle_clicked(None))

        sel = self._startup_tree.get_selection()
        sel.set_mode(Gtk.SelectionMode.SINGLE)
        sel.connect("changed", self._on_startup_selection_changed)

        for model_idx, col_title, width, xalign, expand in (
            (1, "Имя", 170, 0.0, False),
            (2, "Команда", 300, 0.0, True),
            (3, "Источник", 190, 0.0, False),
            (4, "Статус", 90, 0.5, False),
        ):
            rend = Gtk.CellRendererText()
            rend.set_property("xalign", xalign)
            rend.set_property("xpad", 10)
            rend.set_property("ypad", 6)
            rend.set_property("ellipsize", Pango.EllipsizeMode.END)
            if model_idx == 2:
                rend.set_property("font", "DejaVu Sans Mono 9")
            col = Gtk.TreeViewColumn(col_title, rend, text=model_idx)
            col.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            col.set_fixed_width(width)
            col.set_min_width(72)
            col.set_resizable(True)
            col.set_expand(expand)
            col.set_alignment(xalign)
            self._startup_tree.append_column(col)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.add(self._startup_tree)
        table_frame.pack_start(scrolled, True, True, 0)
        page.pack_start(table_frame, True, True, 0)

        return page

    def _on_startup_system_toggled(self, btn):
        self._show_system_startup = btn.get_active()
        entry = self._get_selected_startup_entry()
        keep_id = entry["id"] if entry is not None else None
        self._refresh_startup(keep_id=keep_id)

    def _refresh_startup(self, keep_id=None):
        all_entries = load_startup_entries()
        if self._show_system_startup:
            entries = all_entries
        else:
            entries = [e for e in all_entries if not e.get("is_system", False)]
        self._startup_entries = entries

        it = self._startup_store.get_iter_first()
        selected_iter = None
        for entry in entries:
            status_txt = "Вкл" if entry["enabled"] else "Выкл"
            vals = (entry["id"], entry["name"], entry["command"], entry["source"], status_txt)
            if it is not None:
                self._startup_store.set(it, 0, vals[0], 1, vals[1], 2, vals[2], 3, vals[3], 4, vals[4])
                cur_it = it
                it = self._startup_store.iter_next(it)
            else:
                cur_it = self._startup_store.append(vals)
            if keep_id is not None and entry["id"] == keep_id:
                selected_iter = cur_it

        while it is not None:
            nxt = self._startup_store.iter_next(it)
            self._startup_store.remove(it)
            it = nxt

        sel = self._startup_tree.get_selection()
        if selected_iter is not None:
            sel.select_iter(selected_iter)
        else:
            sel.unselect_all()

        enabled_count = sum(1 for e in entries if e["enabled"])
        hidden_count = len(all_entries) - len(entries)
        extra = f" · скрыто системных: {hidden_count}" if hidden_count > 0 else ""
        if not entries and hidden_count > 0:
            self._lbl_status_left.set_text(
                f"Пользовательских программ нет · скрыто системных: {hidden_count}"
            )
        else:
            self._lbl_status_left.set_text(
                f"Автозагрузка: {len(entries)} записей · включено: {enabled_count}{extra}"
            )
        self._lbl_status_right.set_text("Опрос приостановлен")

    def _get_selected_startup_entry(self):
        model, it = self._startup_tree.get_selection().get_selected()
        if it is None:
            return None
        entry_id = model.get_value(it, 0)
        for e in self._startup_entries:
            if e["id"] == entry_id:
                return e
        return None

    def _on_startup_selection_changed(self, _selection):
        entry = self._get_selected_startup_entry()
        if entry is None:
            self._btn_startup_toggle.set_sensitive(False)
            self._btn_startup_toggle.set_label("Отключить")
            return
        self._btn_startup_toggle.set_sensitive(True)
        self._btn_startup_toggle.set_label("Отключить" if entry["enabled"] else "Включить")

    def _confirm_disable_critical(self, entry):
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.YES_NO,
            text=f"Отключить «{entry['name']}»?",
        )
        dialog.format_secondary_text(
            f"Команда: {entry['command']}\n\n"
            "Это важный компонент графического сеанса (композитор, панель, "
            "сеть, звук или питание). Его отключение может нарушить работу рабочего стола.\n"
            "Продолжить?"
        )
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.YES

    def _on_startup_toggle_clicked(self, _widget):
        entry = self._get_selected_startup_entry()
        if entry is None:
            return
        target_enabled = not entry["enabled"]
        if not target_enabled and is_critical_startup_item(entry["name"], entry["command"]):
            if not self._confirm_disable_critical(entry):
                return

        try:
            if entry["kind"] == "openbox":
                bak = set_openbox_line_enabled(
                    entry["path"],
                    entry["line_idx"],
                    entry["orig_line"],
                    target_enabled,
                )
                self._refresh_startup(keep_id=entry["id"])
                self._lbl_status_right.set_text(f"Сохранено (.bak: {os.path.basename(bak)})")
            else:
                set_desktop_autostart_enabled(
                    entry["path"],
                    entry["user_path"],
                    target_enabled,
                )
                self._refresh_startup(keep_id=entry["id"])
                self._lbl_status_right.set_text("Изменения сохранены в ~/.config/autostart")
        except Exception as exc:
            self._show_error_dialog("Не удалось изменить автозагрузку", str(exc))

    # ------------------------------------------------------------------
    # Переключение вкладок, пауза, сворачивание окна, горячие клавиши
    # ------------------------------------------------------------------

    def _on_switch_tab(self, _btn, tab_id):
        if tab_id == self._active_tab:
            return
        self._active_tab = tab_id
        self._tab_gen += 1
        self._stack.set_visible_child_name(tab_id)

        for tid, btn in self._nav_buttons.items():
            ctx = btn.get_style_context()
            if tid == tab_id:
                ctx.add_class("active")
            else:
                ctx.remove_class("active")

        if tab_id == "startup":
            self._refresh_startup()
        else:
            self._update_status_mode_label()
            self._wake_event.set()

    def _on_window_state(self, _widget, event):
        iconified = bool(event.new_window_state & Gdk.WindowState.ICONIFIED)
        if iconified == self._iconified:
            return False
        self._iconified = iconified
        if not iconified:
            self._update_status_mode_label()
            self._wake_event.set()
        return False

    def _update_status_mode_label(self):
        if self._active_tab == "startup":
            self._lbl_status_right.set_text("Опрос приостановлен")
        elif self._paused:
            self._lbl_status_right.set_text("На паузе")
        else:
            self._lbl_status_right.set_text(f"Обновление: {int(UPDATE_INTERVAL_SEC)} с")

    def _on_pause_toggled(self, btn):
        paused = btn.get_active()
        if paused == self._paused:
            return
        self._paused = paused
        self._btn_pause_proc.set_active(paused)
        self._btn_pause_perf.set_active(paused)
        lbl = "Продолжить" if paused else "Пауза"
        self._btn_pause_proc.set_label(lbl)
        self._btn_pause_perf.set_label(lbl)
        self._update_status_mode_label()
        if not paused:
            self._wake_event.set()

    def _on_search_changed(self, entry):
        self._search_text = entry.get_text().strip().lower()
        self._render_processes_table()

    def _on_sort_column(self, _col, key):
        if self._sort_col == key:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_col = key
            self._sort_desc = key in ("cpu", "mem")
        self._update_sort_indicators()
        self._render_processes_table()

    def _update_sort_indicators(self):
        order = Gtk.SortType.DESCENDING if self._sort_desc else Gtk.SortType.ASCENDING
        for key, col in self._proc_columns.items():
            if key == self._sort_col:
                col.set_sort_indicator(True)
                col.set_sort_order(order)
            else:
                col.set_sort_indicator(False)

    def _on_proc_selection_changed(self, selection):
        _model, it = selection.get_selected()
        self._btn_kill.set_sensitive(it is not None)

    def _get_selected_process(self):
        model, it = self._proc_tree.get_selection().get_selected()
        if it is None:
            return None, None
        return model.get_value(it, 4), model.get_value(it, 5)

    def _on_proc_tree_button_press(self, treeview, event):
        if event.button != 3:
            return False
        path_info = treeview.get_path_at_pos(int(event.x), int(event.y))
        if path_info is None:
            return False
        treeview.get_selection().select_path(path_info[0])
        pids, _name = self._get_selected_process()
        if not pids:
            return False

        menu = Gtk.Menu()
        item_term = Gtk.MenuItem(label="Завершить задачу (SIGTERM)")
        item_term.connect("activate", self._on_end_task_clicked, signal.SIGTERM)
        menu.append(item_term)

        item_kill = Gtk.MenuItem(label="Завершить принудительно (SIGKILL)")
        item_kill.connect("activate", self._on_end_task_clicked, signal.SIGKILL)
        menu.append(item_kill)

        pid_label = f"Копировать PID ({pids[0]})" if len(pids) == 1 else f"Копировать PID ({len(pids)} шт.)"
        item_copy = Gtk.MenuItem(label=pid_label)
        item_copy.connect("activate", self._on_copy_pid, pids)
        menu.append(item_copy)

        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def _on_copy_pid(self, _item, pids):
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        text = ", ".join(str(p) for p in pids) if isinstance(pids, (list, tuple)) else str(pids)
        clipboard.set_text(text, -1)

    def _on_key_press(self, _widget, event):
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and event.keyval in (Gdk.KEY_q, Gdk.KEY_Q):
            self.destroy()
            return True
        if ctrl and event.keyval in (Gdk.KEY_f, Gdk.KEY_F):
            if self._active_tab != "processes":
                self._on_switch_tab(None, "processes")
            self._search_entry.grab_focus()
            return True
        if (
            event.keyval == Gdk.KEY_Delete
            and self._active_tab == "processes"
            and self._proc_tree.has_focus()
        ):
            self._on_end_task_clicked(None, signal.SIGTERM)
            return True
        return False

    def _show_error_dialog(self, title, message):
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dialog.format_secondary_text(message)
        dialog.run()
        dialog.destroy()

    def _on_end_task_clicked(self, _widget, sig=signal.SIGTERM):
        pids, name = self._get_selected_process()
        if not pids:
            return
        self_pid = os.getpid()
        if pids == [self_pid]:
            self._show_error_dialog(
                "Нельзя завершить диспетчер задач",
                "Для выхода закройте окно или нажмите Ctrl+Q.",
            )
            return

        access_denied_pids = []
        last_error = None
        for pid in pids:
            if pid == self_pid:
                continue
            try:
                proc = psutil.Process(pid)
                if sig == signal.SIGKILL:
                    proc.kill()
                else:
                    proc.terminate()
            except psutil.AccessDenied:
                access_denied_pids.append(pid)
            except psutil.NoSuchProcess:
                pass
            except Exception as exc:
                last_error = exc

        if access_denied_pids:
            pid_info = f"PID {access_denied_pids[0]}" if len(access_denied_pids) == 1 else f"{len(access_denied_pids)} процессов"
            self._show_error_dialog(
                "Недостаточно прав",
                (
                    f"Не удалось завершить «{name}» ({pid_info}): отказано в доступе.\n"
                    "Этот процесс принадлежит другому пользователю или системе.\n"
                    "При необходимости запустите диспетчер через pkexec."
                ),
            )
            return
        if last_error is not None:
            self._show_error_dialog(
                "Ошибка завершения процесса",
                str(last_error),
            )
            return

        self._wake_event.set()

    # ------------------------------------------------------------------
    # Фоновый поток: опрашивает строго активную вкладку и замирает в трее/свёрнутом виде
    # ------------------------------------------------------------------

    def _should_poll(self):
        return (
            not self._stop_event.is_set()
            and not self._paused
            and not self._iconified
            and self._active_tab in ("processes", "performance")
        )

    def _poll_loop(self):
        # Небольшая стартовая пауза, чтобы окно успело показаться
        self._wake_event.wait(0.25)
        while not self._stop_event.is_set():
            if not self._should_poll():
                self._wake_event.clear()
                self._wake_event.wait()
                continue

            tab = self._active_tab
            gen = self._tab_gen
            self._wake_event.clear()

            try:
                if tab == "processes":
                    data = self._collector.collect_processes()
                    GLib.idle_add(self._apply_processes_snapshot, data, gen)
                elif tab == "performance":
                    data = self._collector.collect_performance()
                    GLib.idle_add(self._apply_performance_snapshot, data, gen)
            except Exception:
                pass

            self._wake_event.wait(UPDATE_INTERVAL_SEC)

    def _apply_processes_snapshot(self, rows, gen):
        if self._stop_event.is_set() or gen != self._tab_gen or self._active_tab != "processes":
            return False
        self._raw_processes = rows
        self._render_processes_table()
        return False

    def _apply_performance_snapshot(self, snap, gen):
        if self._stop_event.is_set() or gen != self._tab_gen or self._active_tab != "performance":
            return False
        self._last_perf = snap
        self._hist_cpu.append(snap["cpu_pct"])
        self._hist_ram.append(snap["ram_pct"])

        for dname, dinfo in snap["disks"].items():
            if dname not in self._hist_disks:
                self._hist_disks[dname] = (
                    deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN),
                    deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN),
                )
            r_hist, w_hist = self._hist_disks[dname]
            r_hist.append(dinfo["read_bps"])
            w_hist.append(dinfo["write_bps"])

        for nname, ninfo in snap["nets"].items():
            if nname not in self._hist_nets:
                self._hist_nets[nname] = (
                    deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN),
                    deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN),
                )
            rx_hist, tx_hist = self._hist_nets[nname]
            rx_hist.append(ninfo["rx_bps"])
            tx_hist.append(ninfo["tx_bps"])

        self._sync_perf_rail(snap)
        self._render_selected_resource()

        self._lbl_status_left.set_text(
            f"ЦП: {snap['cpu_pct']:.0f}% · Память: {snap['ram_pct']:.0f}% · "
            f"Дисков: {len(snap['disks'])} · Сеть: {len(snap['nets'])}"
        )
        return False

    def _render_processes_table(self):
        # Группировка процессов по имени (как в Диспетчере задач Windows)
        groups = {}
        for pid, name, cpu, mem_mb in self._raw_processes:
            entry = groups.get(name)
            if entry is None:
                groups[name] = [[pid], cpu, mem_mb]
            else:
                entry[0].append(pid)
                entry[1] += cpu
                entry[2] += mem_mb

        grouped_rows = []
        for name, (pids, total_cpu, total_mem) in groups.items():
            pids.sort()
            grouped_rows.append((pids, name, min(100.0, total_cpu), total_mem))

        query = self._search_text
        if query:
            rows = [
                r for r in grouped_rows
                if query in r[1].lower() or any(query in str(p) for p in r[0])
            ]
        else:
            rows = grouped_rows

        if self._sort_col == "pid":
            rows.sort(key=lambda r: r[0][0], reverse=self._sort_desc)
        elif self._sort_col == "name":
            rows.sort(key=lambda r: r[1].lower(), reverse=self._sort_desc)
        elif self._sort_col == "cpu":
            rows.sort(key=lambda r: (r[2], r[3]), reverse=self._sort_desc)
        else:
            rows.sort(key=lambda r: (r[3], r[2]), reverse=self._sort_desc)

        _, selected_name = self._get_selected_process()
        selected_iter = None

        # Обновление Gtk.ListStore на месте: не пересоздаём модель и сохраняем прокрутку
        it = self._proc_store.get_iter_first()
        for pids, base_name, cpu, mem_mb in rows:
            count = len(pids)
            pid_str = str(pids[0]) if count == 1 else "—"
            disp_name = f"{base_name} ({count})" if count > 1 else base_name
            cpu_str = f"{cpu:.1f}"
            mem_str = f"{mem_mb:.1f}"
            if it is not None:
                if (
                    self._proc_store.get_value(it, 0) != pid_str
                    or self._proc_store.get_value(it, 1) != disp_name
                    or self._proc_store.get_value(it, 2) != cpu_str
                    or self._proc_store.get_value(it, 3) != mem_str
                    or self._proc_store.get_value(it, 4) != pids
                    or self._proc_store.get_value(it, 5) != base_name
                ):
                    self._proc_store.set(
                        it, 0, pid_str, 1, disp_name, 2, cpu_str, 3, mem_str, 4, pids, 5, base_name
                    )
                cur_it = it
                it = self._proc_store.iter_next(it)
            else:
                cur_it = self._proc_store.append((pid_str, disp_name, cpu_str, mem_str, pids, base_name))

            if selected_name is not None and base_name == selected_name:
                selected_iter = cur_it

        while it is not None:
            nxt = self._proc_store.iter_next(it)
            self._proc_store.remove(it)
            it = nxt

        sel = self._proc_tree.get_selection()
        if selected_iter is not None:
            sel.select_iter(selected_iter)
        else:
            sel.unselect_all()

        if query:
            self._lbl_status_left.set_text(
                f"Процессов: {len(self._raw_processes)} · Найдено групп: {len(rows)}"
            )
        else:
            self._lbl_status_left.set_text(
                f"Процессов: {len(self._raw_processes)} (групп: {len(grouped_rows)})"
            )

    def _on_destroy(self, _widget):
        self._stop_event.set()
        self._wake_event.set()
        Gtk.main_quit()


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    GLib.set_prgname("yanger-taskmgr")
    GLib.set_application_name(APP_TITLE)
    win = YangerTaskManager()
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
