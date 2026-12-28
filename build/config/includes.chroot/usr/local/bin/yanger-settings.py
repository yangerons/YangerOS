#!/usr/bin/env python3
import subprocess
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk


def run_bg(cmd):
    subprocess.Popen(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


CSS = b"""
window { background-color: #0d0f14; color: #e8eaed; }
.title-lbl { font-size: 22px; font-weight: 600; color: #ffffff; margin: 12px 0 18px 0; }
.tile {
    background-color: #161922;
    border: 1px solid #262b38;
    border-radius: 10px;
    padding: 14px;
}
.tile:hover {
    background-color: #1e2330;
    border-color: #ef4444;
}
.tile-title { font-size: 14px; font-weight: 600; color: #ffffff; }
.tile-sub { font-size: 11.5px; color: #9aa0a6; }
"""


class YangerSettings(Gtk.Window):
    def __init__(self):
        super().__init__(title="Параметры YangerOS")
        self.set_default_size(760, 480)
        self.set_border_width(18)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add(vbox)

        title = Gtk.Label(label="Параметры YangerOS")
        title.get_style_context().add_class("title-lbl")
        vbox.pack_start(title, False, False, 0)

        grid = Gtk.Grid(column_spacing=14, row_spacing=14, column_homogeneous=True)
        vbox.pack_start(grid, True, True, 0)

        tiles = [
            ("Система", "Диспетчер задач, htop, автозапуск", "yanger-taskmgr.py", 0, 0),
            ("Персонализация", "Темы, иконки, шрифты и обои", "lxappearance", 1, 0),
            ("Окна и Рабочий стол", "Настройки Openbox и обоев", "obconf", 2, 0),
            ("Игры и Эффекты", "Отключить Picom (макс. FPS)", "pkill picom", 0, 1),
            ("Включить Эффекты", "Плавные анимации Picom", "pkill picom; picom --config ~/.config/picom/picom.conf -b", 1, 1),
            ("Панель и Меню", "Перезапуск панели Tint2", "pkill tint2; tint2 &", 2, 1),
            ("Терминал и Конфиги", "Редактировать rc.xml / клавиши", "lxterminal -e nano ~/.config/openbox/rc.xml", 0, 2),
            ("Скриншот области", "Быстрый снимок экрана (Ctrl+Shift+S)", "mkdir -p ~/Pictures && scrot -s ~/Pictures/screenshot_%Y-%m-%d_%H-%M-%S.png", 1, 2),
            ("Безопасность", "Заблокировать экран (Win+L)", "dm-tool lock", 2, 2),
        ]

        for name, sub, cmd, col, row in tiles:
            btn = Gtk.Button()
            btn.get_style_context().add_class("tile")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            l1 = Gtk.Label(label=name, xalign=0)
            l1.get_style_context().add_class("tile-title")
            l2 = Gtk.Label(label=sub, xalign=0)
            l2.get_style_context().add_class("tile-sub")
            box.pack_start(l1, False, False, 0)
            box.pack_start(l2, False, False, 0)
            btn.add(box)
            btn.connect("clicked", lambda _, c=cmd: run_bg(c))
            grid.attach(btn, col, row, 1, 1)


if __name__ == "__main__":
    win = YangerSettings()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
