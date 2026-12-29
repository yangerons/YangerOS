#!/usr/bin/env python3
import pwd
import re
import shutil
import shlex
import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk


PICOM_CONFIG = Path.home() / ".config" / "picom" / "picom.conf"
TINT2_CONFIG = Path.home() / ".config" / "tint2" / "tint2rc"
TASKMGR = Path("/usr/local/bin/yanger-taskmgr.py")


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
        self.setting(page, "Экран", "Разрешение, герцовка и режимы мониторов", "Настроить", self.screen_dialog)
        self.setting(page, "Звук", "Общая громкость и отдельные приложения", "Открыть", lambda: run_bg("/usr/local/bin/yanger-mixer"))
        self.setting(page, "Уведомления", "Перезапустить лёгкий демон уведомлений", "Перезапустить", self.restart_dunst)
        self.setting(page, "Питание", "Выключение, перезагрузка и блокировка", "Открыть", lambda: run_bg("/usr/local/bin/yanger-powermenu"))
        self.setting(page, "Диспетчер задач", "Процессы, автозапуск и использование памяти", "Открыть", self.open_task_manager)
        self.setting(page, "Пользователи", "Добавить аккаунт для выбора на экране входа LightDM", "Создать аккаунт", self.create_account_dialog)
        return page

    def build_devices_page(self):
        page = self.page("Устройства", "Настройка мыши, клавиатуры, принтеров и USB.")
        self.setting(page, "Мышь", "Скорость указателя и чувствительность устройств", "Настроить", self.mouse_dialog)
        self.setting(page, "Клавиатура", "Раскладки US/RU/UA и комбинация переключения", "Настроить", self.keyboard_dialog)
        if self.has_printers():
            self.setting(page, "Принтеры", "Подключённые системные принтеры", "Открыть", self.open_printers)
        self.setting(page, "USB", "Подключённые USB-устройства", "Показать", self.show_usb)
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
        page = self.page("Приложения", "Реальные графические программы из установленных .desktop-файлов.")
        self.setting(page, "Установленные программы", "Только приложения, которые появляются в меню YangerOS", "Открыть список", self.show_applications)
        self.setting(page, "Центр приложений", "Запуск установщика системных пакетов", "Открыть", self.open_app_center)
        return page

    @staticmethod
    def process_running(name):
        return subprocess.run(["pgrep", "-x", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

    def open_task_manager(self):
        try:
            subprocess.Popen([str(TASKMGR)], start_new_session=True)
        except OSError as error:
            self.show_message("Диспетчер задач", str(error), error=True)

    def restart_dunst(self):
        run_bg("pkill -x dunst 2>/dev/null || true; dunst >/dev/null 2>&1 &")

    def open_app_center(self):
        if shutil.which("gdebi"):
            run_bg("gdebi")
        else:
            self.show_message("Центр приложений", "Установщик gdebi не установлен в этой сборке.", error=True)

    @staticmethod
    def has_printers():
        try:
            result = subprocess.run(["lpstat", "-p"], capture_output=True, text=True)
        except OSError:
            return False
        return result.returncode == 0 and bool(re.search(r"(?m)^printer\s+", result.stdout))

    @staticmethod
    def xrandr_outputs():
        try:
            result = subprocess.run(["xrandr", "--query"], capture_output=True, text=True)
        except OSError as error:
            return {}, str(error)
        if result.returncode != 0:
            return {}, result.stderr.strip() or "xrandr не смог прочитать конфигурацию экрана."

        outputs = {}
        current = None
        for line in result.stdout.splitlines():
            match = re.match(r"^(\S+) connected(?:\s|$)", line)
            if match:
                current = match.group(1)
                outputs[current] = {}
                continue
            if current is None:
                continue
            match = re.match(r"^\s+(\d+x\d+)\s+(.+)$", line)
            if not match:
                continue
            rates = re.findall(r"(?<!\d)(\d+(?:\.\d+)?)(?:[*+])?", match.group(2))
            outputs[current][match.group(1)] = list(dict.fromkeys(rates))
        return outputs, ""

    def screen_dialog(self):
        outputs, error = self.xrandr_outputs()
        if error:
            self.show_message("Экран", error, error=True)
            return
        if not outputs:
            self.show_message("Экран", "Подключённые мониторы не найдены.", error=True)
            return

        dialog = Gtk.Dialog(title="Настройка экрана", transient_for=self, modal=True)
        dialog.set_default_size(520, 360)
        dialog.add_button("Закрыть", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_border_width(12)
        content.set_spacing(8)

        output_combo = Gtk.ComboBoxText()
        for output in outputs:
            output_combo.append(output, output)
        output_combo.set_active(0)
        resolution_combo = Gtk.ComboBoxText()
        refresh_combo = Gtk.ComboBoxText()
        manual_resolution = Gtk.Entry()
        manual_resolution.set_placeholder_text("например, 1920x1080")
        manual_refresh = Gtk.Entry()
        manual_refresh.set_placeholder_text("например, 75")

        def add_row(label, widget):
            content.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
            content.pack_start(widget, False, False, 0)

        add_row("Монитор", output_combo)
        add_row("Разрешение", resolution_combo)
        add_row("Герцовка", refresh_combo)

        standard_button = Gtk.Button(label="Применить выбранный режим")
        content.pack_start(standard_button, False, False, 4)
        content.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        content.pack_start(Gtk.Label(label="Ручной режим / разгон герцовки", xalign=0), False, False, 0)
        add_row("Разрешение", manual_resolution)
        add_row("Герцовка (Гц)", manual_refresh)
        custom_button = Gtk.Button(label="Добавить режим через cvt")
        content.pack_start(custom_button, False, False, 4)
        warning = Gtk.Label(label="Разгон частоты может погасить экран или повредить монитор. Используйте только безопасные значения.", xalign=0)
        warning.set_line_wrap(True)
        warning.get_style_context().add_class("subtitle")
        content.pack_start(warning, False, False, 0)

        def refresh_modes(*_args):
            output = output_combo.get_active_id()
            resolution_combo.remove_all()
            refresh_combo.remove_all()
            if not output:
                return
            for resolution in outputs[output]:
                resolution_combo.append(resolution, resolution)
            resolution_combo.set_active(0)
            if resolution_combo.get_active_id():
                for rate in outputs[output][resolution_combo.get_active_id()]:
                    refresh_combo.append(rate, rate)
                refresh_combo.set_active(0)

        def refresh_rates(*_args):
            output = output_combo.get_active_id()
            resolution = resolution_combo.get_active_id()
            refresh_combo.remove_all()
            if output and resolution:
                for rate in outputs[output].get(resolution, []):
                    refresh_combo.append(rate, rate)
                refresh_combo.set_active(0)

        def apply_standard(_button):
            output = output_combo.get_active_id()
            resolution = resolution_combo.get_active_id()
            rate = refresh_combo.get_active_id()
            if not output or not resolution:
                self.show_message("Экран", "Выберите монитор и разрешение.", error=True)
                return
            command = ["xrandr", "--output", output, "--mode", resolution]
            if rate:
                command.extend(["--rate", rate])
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0:
                self.show_message("Экран", result.stderr.strip() or "Не удалось применить режим.", error=True)
            else:
                self.show_message("Экран", "Режим экрана применён.")

        def apply_custom(_button):
            output = output_combo.get_active_id()
            mode = manual_resolution.get_text().strip()
            rate = manual_refresh.get_text().strip()
            match = re.fullmatch(r"(\d{3,5})x(\d{3,5})", mode)
            if not output or not match or not re.fullmatch(r"\d+(?:\.\d+)?", rate):
                self.show_message("Экран", "Введите разрешение в формате 1920x1080 и частоту, например 75.", error=True)
                return
            confirm = Gtk.MessageDialog(dialog, Gtk.DialogFlags.MODAL, Gtk.MessageType.WARNING,
                                        Gtk.ButtonsType.OK_CANCEL, "Опасный режим экрана")
            confirm.format_secondary_text("cvt/xrandr --newmode изменит режим только на текущий сеанс. Неподдерживаемая частота может привести к потере изображения.")
            accepted = confirm.run() == Gtk.ResponseType.OK
            confirm.destroy()
            if not accepted:
                return
            try:
                cvt = subprocess.run(["cvt", match.group(1), match.group(2), rate], capture_output=True, text=True)
            except OSError as error:
                self.show_message("Экран", f"Команда cvt недоступна: {error}", error=True)
                return
            modeline = next((line for line in cvt.stdout.splitlines() if re.match(r"^\s*Modeline\s+\"", line)), "")
            modeline_match = re.match(r"^\s*Modeline\s+\"([^\"]+)\"\s+(.+)$", modeline)
            if cvt.returncode != 0 or not modeline_match:
                self.show_message("Экран", cvt.stderr.strip() or "cvt не смог создать modeline.", error=True)
                return
            mode_name = modeline_match.group(1)
            modeline_values = shlex.split(modeline_match.group(2))
            newmode = subprocess.run(["xrandr", "--newmode", mode_name, *modeline_values], capture_output=True, text=True)
            if newmode.returncode != 0 and "already exists" not in newmode.stderr.lower():
                self.show_message("Экран", newmode.stderr.strip() or "Не удалось добавить новый режим.", error=True)
                return
            addmode = subprocess.run(["xrandr", "--addmode", output, mode_name], capture_output=True, text=True)
            if addmode.returncode != 0 and "already" not in addmode.stderr.lower():
                self.show_message("Экран", addmode.stderr.strip() or "Не удалось связать режим с монитором.", error=True)
                return
            applied = subprocess.run(["xrandr", "--output", output, "--mode", mode_name], capture_output=True, text=True)
            if applied.returncode != 0:
                self.show_message("Экран", applied.stderr.strip() or "Не удалось применить ручной режим.", error=True)
            else:
                self.show_message("Экран", f"Ручной режим {mode_name} применён до следующего входа в систему.")

        output_combo.connect("changed", refresh_modes)
        resolution_combo.connect("changed", refresh_rates)
        standard_button.connect("clicked", apply_standard)
        custom_button.connect("clicked", apply_custom)
        refresh_modes()
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def mouse_dialog(self):
        try:
            result = subprocess.run(["xinput", "list", "--short"], capture_output=True, text=True)
        except OSError as error:
            self.show_message("Мышь", str(error), error=True)
            return
        pointers = re.findall(r"id=(\d+).*slave\s+pointer", result.stdout, re.IGNORECASE)
        dialog = Gtk.Dialog(title="Настройка мыши", transient_for=self, modal=True)
        dialog.add_button("Закрыть", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_border_width(12)
        content.set_spacing(8)
        content.pack_start(Gtk.Label(label=result.stdout.strip() or "Устройства ввода не найдены.", xalign=0), False, False, 0)
        speed = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.25, 3.0, 0.05)
        speed.set_value(1.0)
        sensitivity = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -1.0, 1.0, 0.05)
        sensitivity.set_value(0.0)
        for label, scale in (("Скорость указателя (xset m)", speed), ("Чувствительность libinput (xinput)", sensitivity)):
            content.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
            scale.set_value_pos(Gtk.PositionType.RIGHT)
            content.pack_start(scale, False, False, 0)
        apply_button = Gtk.Button(label="Применить")
        content.pack_start(apply_button, False, False, 4)

        def apply(_button):
            errors = []
            xset = subprocess.run(["xset", "m", f"{speed.get_value():.2f}", "10"], capture_output=True, text=True)
            if xset.returncode != 0:
                errors.append(xset.stderr.strip() or "xset m не выполнен")
            for device_id in pointers:
                prop = subprocess.run(["xinput", "--set-prop", device_id, "libinput Accel Speed", f"{sensitivity.get_value():.2f}"],
                                      capture_output=True, text=True)
                if prop.returncode != 0 and "property" not in prop.stderr.lower():
                    errors.append(prop.stderr.strip())
            if errors:
                self.show_message("Мышь", "\n".join(filter(None, errors)), error=True)
            else:
                self.show_message("Мышь", "Скорость и чувствительность применены.")

        apply_button.connect("clicked", apply)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def keyboard_dialog(self):
        dialog = Gtk.Dialog(title="Настройка клавиатуры", transient_for=self, modal=True)
        dialog.add_button("Закрыть", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_border_width(12)
        content.set_spacing(8)
        presets = (("us,ru", "US + RU"), ("us,ru,ua", "US + RU + UA"),
                   ("us,ru,ua,de", "US + RU + UA + DE"), ("us,ru,pl", "US + RU + PL"))
        preset_combo = Gtk.ComboBoxText()
        for layouts, title in presets:
            preset_combo.append(layouts, title)
        preset_combo.set_active(0)
        layouts = Gtk.Entry()
        layouts.set_text("us,ru")
        layouts.set_placeholder_text("коды раскладок через запятую: us,ru,ua")
        switch_combo = Gtk.ComboBoxText()
        switches = (("grp:alt_shift_toggle", "Alt+Shift"), ("grp:ctrl_shift_toggle", "Ctrl+Shift"),
                    ("grp:win_space_toggle", "Win+Space"))
        for option, title in switches:
            switch_combo.append(option, title)
        switch_combo.set_active(0)
        for label, widget in (("Набор раскладок", preset_combo), ("Раскладки вручную", layouts),
                              ("Комбинация переключения", switch_combo)):
            content.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
            content.pack_start(widget, False, False, 0)
        apply_button = Gtk.Button(label="Применить раскладки")
        content.pack_start(apply_button, False, False, 4)

        def choose_preset(_combo):
            if preset_combo.get_active_id():
                layouts.set_text(preset_combo.get_active_id())

        def apply(_button):
            selected = layouts.get_text().strip().lower()
            if not re.fullmatch(r"[a-z0-9_+-]+(?:,[a-z0-9_+-]+)*", selected):
                self.show_message("Клавиатура", "Используйте коды раскладок через запятую, например us,ru,ua.", error=True)
                return
            option = switch_combo.get_active_id()
            result = subprocess.run(["setxkbmap", "-layout", selected, "-option", option], capture_output=True, text=True)
            if result.returncode != 0:
                self.show_message("Клавиатура", result.stderr.strip() or "Не удалось применить раскладки.", error=True)
                return
            autostart = Path.home() / ".config" / "openbox" / "autostart"
            try:
                text = autostart.read_text(encoding="utf-8") if autostart.exists() else ""
                line = f"setxkbmap -layout {selected} -option {option} &"
                pattern = r"(?m)^\s*setxkbmap\s+-layout\s+[^\n]+$"
                if re.search(pattern, text):
                    text = re.sub(pattern, line, text, count=1)
                else:
                    text = text.rstrip("\n") + "\n\n# Keyboard layouts configured in Yanger Settings\n" + line + "\n"
                autostart.parent.mkdir(parents=True, exist_ok=True)
                autostart.write_text(text, encoding="utf-8", newline="\n")
                self.show_message("Клавиатура", "Раскладки применены и сохранены для следующего входа.")
            except OSError as error:
                self.show_message("Клавиатура", f"Раскладки применены, но не сохранены: {error}", error=True)

        preset_combo.connect("changed", choose_preset)
        apply_button.connect("clicked", apply)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def show_usb(self):
        try:
            result = subprocess.run(["lsusb"], capture_output=True, text=True)
        except OSError as error:
            self.show_message("USB", str(error), error=True)
            return
        dialog = Gtk.Dialog(title="USB-устройства", transient_for=self, modal=True)
        dialog.set_default_size(680, 420)
        dialog.add_button("Закрыть", Gtk.ResponseType.CLOSE)
        text_view = Gtk.TextView()
        text_view.set_editable(False)
        text_view.set_monospace(True)
        text_view.get_buffer().set_text(result.stdout.strip() or result.stderr.strip() or "USB-устройства не найдены.")
        scroll = Gtk.ScrolledWindow()
        scroll.set_border_width(10)
        scroll.add(text_view)
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    @staticmethod
    def current_wallpaper():
        configs = sorted(Path.home().glob(".config/pcmanfm/*/desktop-items-*.conf"))
        for config in configs:
            try:
                for line in config.read_text(encoding="utf-8").splitlines():
                    if line.startswith("wallpaper="):
                        wallpaper = line.partition("=")[2].strip()
                        if wallpaper and Path(wallpaper).is_file():
                            return wallpaper
            except OSError:
                continue
        return None

    def refresh_wallpaper(self, wallpaper=None):
        wallpaper = wallpaper or self.current_wallpaper()
        if not wallpaper:
            return
        # Keep the desktop owner alive. Picom and Tint2 must never replace it
        # with a solid X root background while they are being restarted.
        command = (
            "if ! pgrep -x pcmanfm >/dev/null 2>&1; then "
            "pcmanfm --desktop --profile=default >/dev/null 2>&1 & "
            "fi; sleep 0.3; pcmanfm --set-wallpaper=" + shlex.quote(wallpaper)
        )
        run_bg(command)

    def apply_effects(self):
        try:
            PICOM_CONFIG.parent.mkdir(parents=True, exist_ok=True)
            text = PICOM_CONFIG.read_text(encoding="utf-8") if PICOM_CONFIG.exists() else ""
            fading = "true" if self.animations_enabled.get_active() else "false"
            text = re.sub(r"(?m)^(\s*)fading\s*=\s*(true|false);", rf"\1fading = {fading};", text, count=1)
            if not re.search(r"(?m)^\s*fading\s*=", text):
                text += f"\nfading = {fading};\n"
            shadow = "true" if self.shadows_enabled.get_active() else "false"
            text = re.sub(r"(?m)^(\s*)shadow\s*=\s*(true|false);", rf"\1shadow = {shadow};", text, count=1)
            if not re.search(r"(?m)^\s*shadow\s*=", text):
                text += f"shadow = {shadow};\n"
            opacity = self.shadow_opacity.get_value() / 100
            text = re.sub(r"(?m)^(\s*)shadow-opacity\s*=\s*[0-9.]+;", rf"\1shadow-opacity = {opacity:.2f};", text, count=1)
            if not re.search(r"(?m)^\s*shadow-opacity\s*=", text):
                text += f"shadow-opacity = {opacity:.2f};\n"
            PICOM_CONFIG.write_text(text, encoding="utf-8", newline="\n")
            run_bg("pkill -x picom 2>/dev/null || true")
            self.refresh_wallpaper()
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
            self.refresh_wallpaper()
            self.show_message("Tint2", "Параметры панели применены.")
        except OSError as error:
            self.show_message("Tint2", str(error), error=True)

    def choose_wallpaper(self):
        chooser = Gtk.FileChooserDialog(title="Выберите обои", parent=self, action=Gtk.FileChooserAction.OPEN,
                                        buttons=(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK))
        image_filter = Gtk.FileFilter()
        image_filter.set_name("Изображения")
        for pattern in ("*.png", "*.jpg", "*.jpeg", "*.bmp"):
            image_filter.add_pattern(pattern)
        chooser.add_filter(image_filter)
        if chooser.run() == Gtk.ResponseType.OK:
            filename = chooser.get_filename()
            self.refresh_wallpaper(filename)
        chooser.destroy()

    def game_mode(self):
        if self.process_running("picom"):
            run_bg("pkill -x picom; pkill -x dunst")
            self.refresh_wallpaper()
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
            elif not no_password.get_active() and not secret:
                self.show_message("Аккаунт", "Введите пароль или включите вход без пароля.", error=True)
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
        dialog = Gtk.Dialog(title="Установленные приложения", transient_for=self, modal=True)
        dialog.set_default_size(700, 520)
        dialog.add_button("Закрыть", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_border_width(10)
        content.set_spacing(8)
        store = Gtk.ListStore(str, str)
        tree = Gtk.TreeView(model=store)
        tree.append_column(Gtk.TreeViewColumn("Приложение", Gtk.CellRendererText(), text=0))
        tree.append_column(Gtk.TreeViewColumn("Desktop-файл", Gtk.CellRendererText(), text=1))
        tree.get_selection().set_mode(Gtk.SelectionMode.SINGLE)
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.add(tree)
        content.pack_start(scroll, True, True, 0)
        status = Gtk.Label(xalign=0)
        content.pack_start(status, False, False, 0)
        refresh_button = Gtk.Button(label="Обновить список")
        content.pack_start(refresh_button, False, False, 0)

        def refresh():
            store.clear()
            applications = {}
            for directory in (Path("/usr/share/applications"), Path.home() / ".local/share/applications"):
                for desktop_file in sorted(directory.glob("*.desktop")):
                    try:
                        values = {}
                        in_entry = False
                        for raw in desktop_file.read_text(encoding="utf-8", errors="replace").splitlines():
                            line = raw.strip()
                            if line == "[Desktop Entry]":
                                in_entry = True
                                continue
                            if line.startswith("["):
                                in_entry = False
                            if in_entry and line and not line.startswith("#") and "=" in line:
                                key, value = line.split("=", 1)
                                values[key.strip()] = value.strip()
                    except OSError:
                        continue
                    if values.get("Type", "Application") != "Application":
                        continue
                    if values.get("NoDisplay", "").lower() == "true" or values.get("Hidden", "").lower() == "true":
                        continue
                    if not values.get("Exec") and values.get("DBusActivatable", "").lower() != "true":
                        continue
                    name = (values.get("Name[ru_RU]") or values.get("Name[ru]") or values.get("Name") or desktop_file.stem).strip()
                    if name:
                        applications[desktop_file.name] = (name, desktop_file.name)
            for name, desktop_name in sorted(applications.values(), key=lambda item: item[0].casefold()):
                store.append([name, desktop_name])
            status.set_text(f"Найдено приложений: {len(applications)}")

        refresh_button.connect("clicked", lambda _button: refresh())
        refresh()
        dialog.show_all()
        dialog.run()
        dialog.destroy()


if __name__ == "__main__":
    window = YangerSettings()
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()
