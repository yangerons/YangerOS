#!/usr/bin/env python3
import pwd
import re
import shlex
import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk


PICOM_CONFIG = Path.home() / ".config" / "picom" / "picom.conf"
TINT2_CONFIG = Path.home() / ".config" / "tint2" / "tint2rc"


CSS = """
window { background: #0d0f14; color: #e8eaed; }
.title { color: #ffffff; font-size: 22px; font-weight: 600; }
.subtitle { color: #9aa0a6; font-size: 12px; }
.sidebar { background: #11141c; border-right: 1px solid #262b38; }
.category { padding: 12px 14px; color: #cbd5e1; }
.category:selected, .category:hover { background: #242b3a; color: #ffffff; }
.setting-row { background: #161922; border: 1px solid #262b38; border-radius: 8px; padding: 12px; }
.setting-row:hover { border-color: #ef4444; }
.setting-title { color: #ffffff; font-weight: 600; }
.setting-subtitle { color: #9aa0a6; font-size: 11px; }
button.accent { background: #dc2626; color: #ffffff; border: 0; }
button.accent:hover { background: #ef4444; }
scale highlight, switch:checked { background-color: #dc2626; }
"""


def run_bg(command):
    try:
        subprocess.Popen(["/bin/sh", "-c", command], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def open_terminal(command):
    try:
        subprocess.Popen(["lxterminal", "-e", "sh", "-c", command])
    except OSError:
        pass


class YangerSettings(Gtk.Window):
    def __init__(self):
        super().__init__(title="Параметры YangerOS")
        self.set_default_size(980, 680)
        self.set_border_width(18)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.add(root)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sidebar.set_size_request(190, -1)
        sidebar.get_style_context().add_class("sidebar")
        root.pack_start(sidebar, False, False, 0)
        brand = Gtk.Label(label="YangerOS\nПараметры", xalign=0)
        brand.get_style_context().add_class("title")
        sidebar.pack_start(brand, False, False, 14)
        self.categories = Gtk.ListBox()
        self.categories.set_selection_mode(Gtk.SelectionMode.SINGLE)
        sidebar.pack_start(self.categories, True, True, 0)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_margin_start(22)
        root.pack_start(self.stack, True, True, 0)

        self.add_category("Система", self.build_system_page)
        self.add_category("Устройства", self.build_devices_page)
        self.add_category("Сеть и интернет", self.build_network_page)
        self.add_category("Персонализация", self.build_personalization_page)
        self.add_category("Приложения", self.build_applications_page)
        self.categories.connect("row-selected", self.category_selected)
        self.categories.select_row(self.categories.get_row_at_index(0))

    def add_category(self, title, builder):
        key = "category-" + str(len(self.stack.get_children()))
        row = Gtk.ListBoxRow()
        row.set_name(key)
        label = Gtk.Label(label=title, xalign=0)
        label.get_style_context().add_class("category")
        row.add(label)
        self.categories.add(row)
        self.stack.add_named(builder(), key)

    def category_selected(self, _listbox, row):
        if row:
            self.stack.set_visible_child_name(row.get_name())

    def heading(self, title, description):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title_label = Gtk.Label(label=title, xalign=0)
        title_label.get_style_context().add_class("title")
        desc_label = Gtk.Label(label=description, xalign=0)
        desc_label.get_style_context().add_class("subtitle")
        desc_label.set_line_wrap(True)
        box.pack_start(title_label, False, False, 0)
        box.pack_start(desc_label, False, False, 12)
        return box

    def page(self, title, description):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.pack_start(self.heading(title, description), False, False, 0)
        return page

    def setting(self, parent, title, description, button_text, callback):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.get_style_context().add_class("setting-row")
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        title_label = Gtk.Label(label=title, xalign=0)
        title_label.get_style_context().add_class("setting-title")
        sub_label = Gtk.Label(label=description, xalign=0)
        sub_label.get_style_context().add_class("setting-subtitle")
        sub_label.set_line_wrap(True)
        labels.pack_start(title_label, False, False, 0)
        labels.pack_start(sub_label, False, False, 0)
        row.pack_start(labels, True, True, 0)
        button = Gtk.Button(label=button_text)
        button.connect("clicked", lambda _button: callback())
        row.pack_end(button, False, False, 0)
        parent.pack_start(row, False, False, 0)
        return row

    def show_message(self, title, message, error=False):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True,
                                   message_type=Gtk.MessageType.ERROR if error else Gtk.MessageType.INFO,
                                   buttons=Gtk.ButtonsType.OK, text=title)
        dialog.format_secondary_text(message)
        dialog.run()
        dialog.destroy()

    def build_system_page(self):
        page = self.page("Система", "Экран, звук, уведомления, питание и контроль ресурсов.")
        self.setting(page, "Экран", "Разрешение и расположение мониторов", "Открыть", lambda: run_bg("lxrandr"))
        self.setting(page, "Звук", "Громкость и устройства ALSA", "Открыть", lambda: open_terminal("alsamixer"))
        self.setting(page, "Уведомления", "Перезапустить лёгкий демон уведомлений", "Перезапустить", lambda: run_bg("pkill -x dunst; dunst >/dev/null 2>&1 &"))
        self.setting(page, "Питание", "Выключение, перезагрузка и блокировка", "Открыть", lambda: run_bg("/usr/local/bin/yanger-powermenu"))
        self.setting(page, "Диспетчер задач", "Процессы, автозапуск и использование памяти", "Открыть", lambda: run_bg("python3 /usr/local/bin/yanger-taskmgr.py"))
        self.setting(page, "Пользователи", "Добавить аккаунт для выбора на экране входа LightDM", "Создать аккаунт", self.create_account_dialog)
        return page

    def build_devices_page(self):
        page = self.page("Устройства", "Настройка мыши, клавиатуры, принтеров и USB.")
        self.setting(page, "Мышь", "Список устройств ввода и их параметры", "Открыть", lambda: open_terminal("if command -v xinput >/dev/null; then xinput list; else echo 'xinput не установлен'; fi; read -r"))
        self.setting(page, "Клавиатура", "Текущая раскладка и переключение US/RU", "Открыть", lambda: open_terminal("setxkbmap -query; echo; echo 'Alt+Shift переключает раскладку'; read -r"))
        self.setting(page, "Принтеры", "Системные принтеры (если подключены)", "Открыть", self.open_printers)
        self.setting(page, "USB", "Подключённые USB-устройства", "Показать", lambda: open_terminal("if command -v lsusb >/dev/null; then lsusb; else echo 'lsusb не установлен'; fi; read -r"))
        return page

    def build_network_page(self):
        page = self.page("Сеть и интернет", "Wi-Fi, Ethernet и VPN через NetworkManager.")
        self.setting(page, "Wi-Fi и Ethernet", "Подключения, IP-адреса и DNS", "Настроить", lambda: run_bg("nm-connection-editor"))
        self.setting(page, "VPN", "Создание и редактирование VPN-подключений", "Настроить VPN", lambda: run_bg("nm-connection-editor"))
        self.setting(page, "Состояние сети", "Быстрый просмотр активных подключений", "Показать", lambda: open_terminal("nmcli connection show; echo; nmcli device status; read -r"))
        return page

    def build_personalization_page(self):
        page = self.page("Персонализация", "Тёмная тема Win10, Picom, панель Tint2 и обои.")
        effects = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        effects.get_style_context().add_class("setting-row")
        effects_label = Gtk.Label(label="Picom: анимации и тени", xalign=0)
        effects_label.get_style_context().add_class("setting-title")
        effects.pack_start(effects_label, False, False, 0)
        self.picom_enabled = Gtk.CheckButton(label="Включить Picom")
        self.picom_enabled.set_active(self.process_running("picom"))
        self.animations_enabled = Gtk.CheckButton(label="Анимации окон")
        self.animations_enabled.set_active(True)
        self.shadows_enabled = Gtk.CheckButton(label="Тени окон")
        self.shadows_enabled.set_active(True)
        effects.pack_start(self.picom_enabled, False, False, 0)
        effects.pack_start(self.animations_enabled, False, False, 0)
        effects.pack_start(self.shadows_enabled, False, False, 0)
        shadow_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        shadow_line.pack_start(Gtk.Label(label="Прозрачность тени", xalign=0), False, False, 0)
        self.shadow_opacity = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.shadow_opacity.set_value(35)
        self.shadow_opacity.set_hexpand(True)
        self.shadow_opacity.set_value_pos(Gtk.PositionType.RIGHT)
        shadow_line.pack_start(self.shadow_opacity, True, True, 0)
        effects.pack_start(shadow_line, False, False, 0)
        apply_effects = Gtk.Button(label="Применить эффекты")
        apply_effects.get_style_context().add_class("accent")
        apply_effects.connect("clicked", lambda _button: self.apply_effects())
        effects.pack_start(apply_effects, False, False, 0)
        page.pack_start(effects, False, False, 0)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        panel.get_style_context().add_class("setting-row")
        panel_title = Gtk.Label(label="Панель Tint2", xalign=0)
        panel_title.get_style_context().add_class("setting-title")
        panel.pack_start(panel_title, False, False, 0)
        panel_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        panel_line.pack_start(Gtk.Label(label="Положение", xalign=0), False, False, 0)
        self.panel_position = Gtk.ComboBoxText()
        self.panel_position.append("bottom center horizontal", "Снизу")
        self.panel_position.append("top center horizontal", "Сверху")
        self.panel_position.set_active(0)
        panel_line.pack_start(self.panel_position, False, False, 0)
        self.panel_autohide = Gtk.CheckButton(label="Автоскрытие")
        panel_line.pack_start(self.panel_autohide, False, False, 0)
        panel.pack_start(panel_line, False, False, 0)
        apply_panel = Gtk.Button(label="Применить панель")
        apply_panel.connect("clicked", lambda _button: self.apply_panel())
        panel.pack_start(apply_panel, False, False, 0)
        page.pack_start(panel, False, False, 0)
        self.setting(page, "Темы и обои", "GTK-тема, значки и изображение рабочего стола", "Настроить", self.choose_wallpaper)
        self.setting(page, "Игровой режим / Макс. FPS", "Отключает Picom и фоновые уведомления для игр", "Включить", self.game_mode)
        return page

    def build_applications_page(self):
        page = self.page("Приложения", "Установленные программы и безопасное удаление пакетов.")
        self.setting(page, "Установленные программы", "Список пакетов Debian с удалением через авторизацию", "Открыть список", self.show_applications)
        self.setting(page, "Центр приложений", "Запуск установщика AppImage и системного менеджера пакетов", "Открыть", lambda: run_bg("if command -v gdebi >/dev/null; then gdebi; else nm-connection-editor; fi"))
        return page

    @staticmethod
    def process_running(name):
        return subprocess.run(["pgrep", "-x", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

    def apply_effects(self):
        try:
            PICOM_CONFIG.parent.mkdir(parents=True, exist_ok=True)
            text = PICOM_CONFIG.read_text(encoding="utf-8")
            animations = ("animations = (\n  { triggers = [\"open\",\"show\"]; preset = \"appear\"; scale = 0.85; duration = 0.22; },\n"
                          "  { triggers = [\"close\",\"hide\"]; preset = \"disappear\"; scale = 0.85; duration = 0.18; }\n);\n") if self.animations_enabled.get_active() else "animations = ();\n"
            text = re.sub(r"(?ms)^animations\s*=\s*\(.*?^\);\s*", animations, text, count=1)
            shadow = "true" if self.shadows_enabled.get_active() else "false"
            text = re.sub(r"(?m)^(\s*)shadow\s*=\s*(true|false);", rf"\1shadow = {shadow};", text, count=1)
            opacity = self.shadow_opacity.get_value() / 100
            text = re.sub(r"(?m)^(\s*)shadow-opacity\s*=\s*[0-9.]+;", rf"\1shadow-opacity = {opacity:.2f};", text, count=1)
            PICOM_CONFIG.write_text(text, encoding="utf-8", newline="\n")
            run_bg("pkill -x picom 2>/dev/null || true")
            if self.picom_enabled.get_active():
                run_bg("picom --config ~/.config/picom/picom.conf -b")
            self.show_message("Picom", "Параметры эффектов применены.")
        except OSError as error:
            self.show_message("Picom", str(error), error=True)

    def apply_panel(self):
        try:
            text = TINT2_CONFIG.read_text(encoding="utf-8")
            position = self.panel_position.get_active_id()
            autohide = "1" if self.panel_autohide.get_active() else "0"
            text = re.sub(r"(?m)^panel_position\s*=.*$", f"panel_position = {position}", text)
            text = re.sub(r"(?m)^autohide\s*=.*$", f"autohide = {autohide}", text)
            TINT2_CONFIG.write_text(text, encoding="utf-8", newline="\n")
            run_bg("pkill -x tint2 2>/dev/null || true; sleep 0.2; tint2 >/dev/null 2>&1 &")
            self.show_message("Tint2", "Параметры панели применены.")
        except OSError as error:
            self.show_message("Tint2", str(error), error=True)

    def choose_wallpaper(self):
        run_bg("lxappearance")
        chooser = Gtk.FileChooserDialog(title="Выберите обои", parent=self, action=Gtk.FileChooserAction.OPEN,
                                        buttons=(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK))
        image_filter = Gtk.FileFilter()
        image_filter.set_name("Изображения")
        for pattern in ("*.png", "*.jpg", "*.jpeg", "*.bmp"):
            image_filter.add_pattern(pattern)
        chooser.add_filter(image_filter)
        if chooser.run() == Gtk.ResponseType.OK:
            filename = chooser.get_filename()
            run_bg("pcmanfm --set-wallpaper=" + shlex.quote(filename))
        chooser.destroy()

    def game_mode(self):
        if self.process_running("picom"):
            run_bg("pkill -x picom; pkill -x dunst")
            self.show_message("Игровой режим", "Picom и уведомления отключены. Максимум FPS включён.")
        else:
            run_bg("dunst >/dev/null 2>&1 &")
            if self.picom_enabled.get_active():
                run_bg("picom --config ~/.config/picom/picom.conf -b")
            self.show_message("Рабочий режим", "Фоновые эффекты и уведомления восстановлены.")

    def open_printers(self):
        if subprocess.run(["/bin/sh", "-c", "command -v system-config-printer"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            run_bg("system-config-printer")
        else:
            open_terminal("echo 'Системный принтерный модуль не установлен'; read -r")

    def create_account_dialog(self):
        dialog = Gtk.Dialog(title="Создать аккаунт", transient_for=self, modal=True)
        dialog.add_button("Отмена", Gtk.ResponseType.CANCEL)
        dialog.add_button("Создать", Gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_border_width(12)
        username = Gtk.Entry()
        username.set_placeholder_text("Ник (например, gamer)")
        password = Gtk.Entry()
        password.set_visibility(False)
        password.set_placeholder_text("Пароль (необязательно)")
        no_password = Gtk.CheckButton(label="Вход без пароля")
        no_password.connect("toggled", lambda button: password.set_sensitive(not button.get_active()))
        for label, widget in (("Ник", username), ("Пароль", password)):
            content.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
            content.pack_start(widget, False, False, 0)
        content.pack_start(no_password, False, False, 4)
        dialog.show_all()
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            name = username.get_text().strip()
            secret = password.get_text()
            if not re.fullmatch(r"[a-z_][a-z0-9_-]*[$]?", name):
                self.show_message("Аккаунт", "Ник должен содержать латинские буквы, цифры, _ или - и начинаться с буквы.", error=True)
            elif name in {entry.pw_name for entry in pwd.getpwall()}:
                self.show_message("Аккаунт", "Такой аккаунт уже существует.", error=True)
            else:
                self.create_account(name, secret if secret and not no_password.get_active() else None)
        dialog.destroy()

    def create_account(self, name, password):
        try:
            result = subprocess.run(["pkexec", "useradd", "-m", "-s", "/bin/bash", name], capture_output=True, text=True)
            if result.returncode != 0:
                self.show_message("Аккаунт", result.stderr.strip() or "Не удалось создать аккаунт.", error=True)
                return
            if password is None:
                result = subprocess.run(["pkexec", "passwd", "-d", name], capture_output=True, text=True)
            else:
                result = subprocess.run(["pkexec", "chpasswd"], input=f"{name}:{password}\n", capture_output=True, text=True)
            if result.returncode == 0:
                self.show_message("Аккаунт создан", f"Пользователь {name} добавлен и появится в списке LightDM.")
            else:
                self.show_message("Аккаунт", result.stderr.strip() or "Аккаунт создан, но пароль не удалось установить.", error=True)
        except OSError:
            self.show_message("Аккаунт", "Команда pkexec недоступна в этой системе.", error=True)

    def show_applications(self):
        dialog = Gtk.Dialog(title="Установленные программы", transient_for=self, modal=True)
        dialog.set_default_size(700, 520)
        dialog.add_button("Закрыть", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_border_width(10)
        content.set_spacing(8)
        store = Gtk.ListStore(str)
        tree = Gtk.TreeView(model=store)
        tree.append_column(Gtk.TreeViewColumn("Пакет", Gtk.CellRendererText(), text=0))
        tree.get_selection().set_mode(Gtk.SelectionMode.SINGLE)
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.add(tree)
        content.pack_start(scroll, True, True, 0)
        remove = Gtk.Button(label="Удалить выбранный пакет")
        content.pack_start(remove, False, False, 0)

        def refresh():
            store.clear()
            result = subprocess.run(["dpkg-query", "-W", "-f=${binary:Package}\t${Status}\n"], capture_output=True, text=True)
            packages = []
            for line in result.stdout.splitlines():
                parts = line.split("\t", 1)
                if len(parts) == 2 and parts[1] == "install ok installed":
                    packages.append(parts[0])
            for package in sorted(packages):
                store.append([package])

        def remove_selected(_button):
            model, selected = tree.get_selection().get_selected()
            if not selected:
                self.show_message("Приложения", "Сначала выберите пакет.", error=True)
                return
            package = model[selected][0]
            confirm = Gtk.MessageDialog(dialog, Gtk.DialogFlags.MODAL, Gtk.MessageType.WARNING,
                                        Gtk.ButtonsType.OK_CANCEL, "Удалить пакет?")
            confirm.format_secondary_text(package)
            accepted = confirm.run() == Gtk.ResponseType.OK
            confirm.destroy()
            if accepted:
                result = subprocess.run(["pkexec", "apt-get", "remove", "-y", package], capture_output=True, text=True)
                if result.returncode != 0:
                    self.show_message("Удаление", result.stderr.strip() or "Не удалось удалить пакет.", error=True)
                refresh()

        remove.connect("clicked", remove_selected)
        refresh()
        dialog.show_all()
        dialog.run()
        dialog.destroy()


if __name__ == "__main__":
    window = YangerSettings()
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()
