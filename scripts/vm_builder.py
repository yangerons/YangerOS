#!/usr/bin/env python3
r"""
Host orchestrator:
- Packs E:\nado\MyOS\build into project.tar with LF line endings and exact POSIX modes
- Stores ALL cache, builder.qcow2, base image, kernel, and logs in E:\nado\MyOS\cache (never deleted)
- Serves bootstrap.sh & project.tar on 127.0.0.1:18080 (accessible from QEMU as 10.0.2.2:18080)
- Receives YangerOS.iso via streaming HTTP PUT directly to E:\nado\MyOS\YangerOS.iso
- Launches QEMU directly via -kernel/-initrd with init=/bin/bash (fast, skips systemd hangs)
- Streams concise live progress to stdout and full serial log to E:\nado\MyOS\cache\logs\serial.log
"""
import http.server
import io
import os
import re
import socket
import socketserver
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

BUILD_DIR = Path(r"E:\nado\MyOS\build")
CACHE_DIR = Path(r"E:\nado\MyOS\cache")
LOGS_DIR = CACHE_DIR / "logs"
OUT_DIR = Path(r"E:\nado\MyOS")
QEMU_EXE = Path(r"E:\nado\MyOS\tools\qemu\qemu-system-x86_64.exe")
VM_DISK = CACHE_DIR / "builder.qcow2"
KERNEL_PATH = CACHE_DIR / "kernel" / "vmlinuz-6.12.122+deb13-amd64"
INITRD_PATH = CACHE_DIR / "kernel" / "initrd.img-6.12.122+deb13-amd64"
SERIAL_LOG = LOGS_DIR / "serial.log"
BOOTSTRAP_SH = Path(r"E:\nado\MyOS\scripts\bootstrap.sh")
THORIUM_DEB = BUILD_DIR / "config" / "packages.chroot" / "thorium-browser_159.0.8154.74_SSE3.deb"
PORT = 18080
SERIAL_PORT = 14444

PROJECT_TAR_BYTES = b""
UPLOAD_DONE = threading.Event()
BUILD_SUCCESS = False
BUILD_FAILED = False

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


def build_project_tar() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for path in sorted(BUILD_DIR.rglob("*")):
            if path.is_dir():
                continue
            rel = path.relative_to(BUILD_DIR).as_posix()
            if rel.endswith(".deb"):
                continue
            data = path.read_bytes()
            is_exec = (
                rel == "build.sh"
                or rel.startswith("config/hooks/")
                or rel.startswith("config/includes.chroot/usr/local/bin/")
                or rel.endswith("/openbox/autostart")
                or rel.endswith("/.xinitrc")
                or (rel.endswith(".desktop") and "/Desktop/" in rel)
            )
            info = tarfile.TarInfo(name=rel)
            info.size = len(data)
            info.mode = 0o755 if is_exec else 0o644
            info.uid = 0
            info.gid = 0
            info.uname = "root"
            info.gname = "root"
            info.mtime = int(time.time())
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/bootstrap.sh":
            data = BOOTSTRAP_SH.read_bytes().replace(b"\r\n", b"\n")
            self.send_response(200)
            self.send_header("Content-Type", "text/x-sh")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            print("[HTTP] Served bootstrap.sh", flush=True)
        elif self.path == "/project.tar":
            self.send_response(200)
            self.send_header("Content-Type", "application/x-tar")
            self.send_header("Content-Length", str(len(PROJECT_TAR_BYTES)))
            self.end_headers()
            self.wfile.write(PROJECT_TAR_BYTES)
            print(f"[HTTP] Served project.tar ({len(PROJECT_TAR_BYTES)} bytes)", flush=True)
        elif self.path == "/thorium.deb":
            sz = THORIUM_DEB.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.debian.binary-package")
            self.send_header("Content-Length", str(sz))
            self.end_headers()
            with open(THORIUM_DEB, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            print(f"[HTTP] Served thorium.deb ({sz} bytes)", flush=True)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else b""
        if self.path == "/log":
            msg = body.decode("utf-8", errors="replace").strip()
            print(msg, flush=True)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_PUT(self):
        if not self.path.startswith("/upload/"):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        fname = os.path.basename(self.path[len("/upload/"):])
        if fname == "YangerOS.iso":
            dest = OUT_DIR / "YangerOS.iso"
            part = CACHE_DIR / "YangerOS.iso.part"
        else:
            dest = LOGS_DIR / fname
            part = LOGS_DIR / (fname + ".part")

        length = int(self.headers.get("Content-Length", "0"))
        print(f"[HTTP] Receiving {fname} ({length / (1024*1024):.1f} MB)...", flush=True)
        written = 0
        last_report = 0
        with open(part, "wb") as f:
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                f.write(chunk)
                written += len(chunk)
                remaining -= len(chunk)
                if written - last_report >= 100 * 1024 * 1024:
                    print(f"[HTTP] Uploaded {written / (1024*1024):.0f} / {length / (1024*1024):.0f} MB", flush=True)
                    last_report = written

        if written != length:
            print(f"[HTTP] ERROR: Incomplete upload for {fname}: {written}/{length}", flush=True)
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        os.replace(part, dest)
        print(f"[HTTP] Saved {dest} ({written} bytes)", flush=True)
        if fname == "YangerOS.iso":
            UPLOAD_DONE.set()
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serial_worker(stop_evt: threading.Event):
    global BUILD_SUCCESS, BUILD_FAILED
    sock = None
    for _ in range(60):
        if stop_evt.is_set():
            return
        try:
            sock = socket.create_connection(("127.0.0.1", SERIAL_PORT), timeout=5)
            break
        except OSError:
            time.sleep(0.5)
    if sock is None:
        print("[SERIAL] Could not connect to QEMU serial port!", flush=True)
        return

    sock.settimeout(1.0)
    bootstrapped = False
    buf = ""
    line_buf = ""

    with open(SERIAL_LOG, "w", encoding="utf-8", errors="replace") as logf:
        while not stop_evt.is_set():
            try:
                data = sock.recv(4096)
                if not data:
                    break
                text = data.decode("utf-8", errors="replace")
                logf.write(text)
                logf.flush()

                clean = ANSI_RE.sub("", text).replace("\r", "")
                buf = (buf + clean)[-6000:]
                line_buf += clean

                while "\n" in line_buf:
                    ln, line_buf = line_buf.split("\n", 1)
                    ln = ln.strip()
                    if ln and (
                        bootstrapped
                        or any(k in ln for k in ("init process", "no job control", "NET_OK", "ERROR", "FAILED", "Bootstrap", "BOOTSTRAP", "YangerOS", "Kernel panic", "PROGRESS"))
                    ):
                        print(f"[VM] {ln[:200]}", flush=True)

                if not BUILD_SUCCESS and "===YANGEROS_BUILD_SUCCESS===" in buf:
                    BUILD_SUCCESS = True
                    print("[SERIAL] Detected YANGEROS_BUILD_SUCCESS!", flush=True)
                elif not BUILD_FAILED and "===YANGEROS_BUILD_FAILED===" in buf:
                    BUILD_FAILED = True
                    print("[SERIAL] Detected YANGEROS_BUILD_FAILED!", flush=True)

                if not bootstrapped and (
                    "no job control in this shell" in buf
                    or "root@(none):/#" in buf
                    or "bash-5." in buf
                ):
                    print("[SERIAL] Inside init=/bin/bash -> mounting filesystems, starting network & bootstrap.sh!", flush=True)
                    time.sleep(0.5)
                    cmd = (
                        "export TERM=xterm PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin; "
                        "mount -o remount,rw,noatime,commit=600 /; "
                        "mount -t proc proc /proc 2>/dev/null || true; "
                        "mount -t sysfs sysfs /sys 2>/dev/null || true; "
                        "mount -t devtmpfs devtmpfs /dev 2>/dev/null || true; "
                        "mkdir -p /dev/pts /dev/shm /run /tmp; "
                        "mount -t devpts devpts /dev/pts 2>/dev/null || true; "
                        "mount -t tmpfs tmpfs /dev/shm 2>/dev/null || true; "
                        "mount -t tmpfs tmpfs /run 2>/dev/null || true; "
                        "chmod 1777 /tmp /dev/shm; "
                        "ln -sf /proc/self/fd /dev/fd 2>/dev/null || true; "
                        "modprobe virtio_net 2>/dev/null || true; "
                        "ip link set lo up; "
                        "IFACE=$(ls /sys/class/net | grep -v '^lo$' | head -n1); "
                        "echo \"IFACE=$IFACE\"; "
                        "ip link set \"$IFACE\" up; "
                        "ip addr replace 10.0.2.15/24 dev \"$IFACE\"; "
                        "ip route replace default via 10.0.2.2 dev \"$IFACE\"; "
                        "rm -f /etc/resolv.conf; "
                        "printf 'nameserver 10.0.2.3\\nnameserver 1.1.1.1\\n' > /etc/resolv.conf; "
                        "echo NET_OK; "
                        "python3 -c \"import urllib.request; "
                        "open('/root/bootstrap.sh','wb').write(urllib.request.urlopen('http://10.0.2.2:18080/bootstrap.sh').read())\" "
                        "&& bash /root/bootstrap.sh\n"
                    )
                    sock.sendall(cmd.encode("utf-8"))
                    bootstrapped = True
                    buf = ""
                    time.sleep(0.5)
            except socket.timeout:
                continue
            except OSError:
                break
    try:
        sock.close()
    except OSError:
        pass


def main():
    global PROJECT_TAR_BYTES
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    PROJECT_TAR_BYTES = build_project_tar()
    print(f"[HOST] Packed project.tar ({len(PROJECT_TAR_BYTES)} bytes)", flush=True)

    server = ThreadedHTTPServer(("127.0.0.1", PORT), Handler)
    http_thread = threading.Thread(target=server.serve_forever, daemon=True)
    http_thread.start()
    print(f"[HOST] HTTP server listening on http://127.0.0.1:{PORT}", flush=True)

    qemu_cmd = [
        str(QEMU_EXE),
        "-name", "YangerOS-Builder",
        "-machine", "q35",
        "-accel", "tcg,thread=multi,tb-size=256",
        "-cpu", "qemu64",
        "-m", "1408",
        "-smp", "2",
        "-display", "none",
        "-monitor", "none",
        "-serial", f"tcp:127.0.0.1:{SERIAL_PORT},server=on,wait=off",
        "-drive", f"file={VM_DISK},if=virtio,format=qcow2,cache=writeback,aio=threads",
        "-kernel", str(KERNEL_PATH),
        "-initrd", str(INITRD_PATH),
        "-append", "root=PARTUUID=f66076cb-89b7-4c63-94af-dfdfe334b074 rw console=ttyS0,115200 init=/bin/bash",
        "-netdev", "user,id=net0",
        "-device", "virtio-net-pci,netdev=net0",
        "-no-reboot",
    ]
    print("[HOST] Launching QEMU:", " ".join(qemu_cmd), flush=True)
    stop_evt = threading.Event()
    proc = subprocess.Popen(qemu_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    st = threading.Thread(target=serial_worker, args=(stop_evt,), daemon=True)
    st.start()

    try:
        rc = proc.wait()
        print(f"[HOST] QEMU exited with code {rc}", flush=True)
    except KeyboardInterrupt:
        proc.terminate()
        rc = 130
    finally:
        stop_evt.set()
        st.join(timeout=5)
        server.shutdown()

    if proc.stdout:
        extra = proc.stdout.read()
        if extra.strip():
            print("[QEMU OUT]", extra.strip(), flush=True)

    if BUILD_SUCCESS and UPLOAD_DONE.is_set() and (OUT_DIR / "YangerOS.iso").exists():
        # Clean leftover temporary .part files (keeps builder.qcow2, kernel, logs, and lb-cache intact)
        for p in list(CACHE_DIR.glob("*.part")) + list(LOGS_DIR.glob("*.part")):
            try:
                p.unlink()
            except OSError:
                pass
        print("[HOST] Cleanup done (cache preserved in D:\\nado\\MyOS\\cache).", flush=True)
        print("[HOST] SUCCESS: YangerOS.iso is ready!", flush=True)
        sys.exit(0)
    else:
        print(f"[HOST] FAILURE: success={BUILD_SUCCESS}, failed={BUILD_FAILED}, upload_done={UPLOAD_DONE.is_set()}", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
