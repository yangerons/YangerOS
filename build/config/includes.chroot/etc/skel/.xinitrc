#!/bin/sh
export XDG_CURRENT_DESKTOP=Openbox
export GTK_THEME=Adwaita:dark
export QT_STYLE_OVERRIDE=adwaita-dark
export LANG=ru_RU.UTF-8
export LC_ALL=ru_RU.UTF-8
exec dbus-run-session -- openbox-session
