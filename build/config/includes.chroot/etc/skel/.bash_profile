# Auto-start Openbox desktop on tty1
if [ -z "${DISPLAY:-}" ] && [ "$(tty)" = "/dev/tty1" ]; then
    exec startx -- -nolisten tcp >/tmp/yanger-xorg.log 2>&1
fi
