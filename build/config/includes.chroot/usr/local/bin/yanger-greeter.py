#!/usr/bin/env python3
"""Small LightDM greeter with account creation on the login screen."""

import pwd
import re
import shutil
import subprocess

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("LightDM", "1")
from gi.repository import Gtk, LightDM, Gdk


USERNAME = re.compile(r"[a-z_][a-z0-9_-]*[$]?\Z")
CSS = """
window { background: #0d0f14; color: #e8eaed; }
.card { background: #161922; border: 1px solid #262b38; border-radius: 14px; padding: 26px; }
.title { color: #ffffff; font-size: 28px; font-weight: 700; }
.subtitle { color: #9aa0a6; }
entry, combobox button { background: #0d0f14; color: #ffffff; border: 1px solid #343a4c; border-radius: 8px; padding: 9px; }
button { padding: 9px 16px; }
button.login { background: #dc2626; color: #ffffff; border: 0; }
button.login:hover { background: #ef4444; }
button.secondary { background: #242938; color: #e8eaed; border: 0; }
label.message { color: #fca5a5; }
"""


class YangerGreeter:
    def __init__(self):
        self.greeter = LightDM.Greeter()
        self.login_clicked = False
        self.password_prompt = False
        self.greeter.connect("show-prompt", self.show_prompt)
        self.greeter.connect("show-message", self.show_message)
        self.greeter.connect("authentication-complete", self.authentication_complete)
        self.greeter.connect_to_daemon_sync()
        self.polkit_agent = None
        if shutil.which("lxpolkit"):
            self.polkit_agent = subprocess.Popen(
                ["lxpolkit"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

        self.window = Gtk.Window(title="YangerOS")
        self.window.set_decorated(False)
        self.window.set_default_size(720, 560)
        self.window.connect("delete-event", lambda *_: Gtk.main_quit())
        self.window.connect("key-press-event", self.key_press)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_halign(Gtk.Align.CENTER)
        outer.set_valign(Gtk.Align.CENTER)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.set_size_request(430, -1)
        card.get_style_context().add_class("card")
        outer.pack_start(card, False, False, 0)
        self.window.add(outer)

        title = Gtk.Label(label="YangerOS", xalign=0)
        title.get_style_context().add_class("title")
        card.pack_start(title, False, False, 0)
        subtitle = Gtk.Label(label="Выберите аккаунт и войдите в систему", xalign=0)
        subtitle.get_style_context().add_class("subtitle")
        card.pack_start(subtitle, False, False, 4)

        card.pack_start(Gtk.Label(label="Пользователь", xalign=0), False, False, 0)
        # The dropdown shows existing accounts, while its editable entry keeps
        # LightDM's manual-login option usable for an account not yet cached.
        self.users = Gtk.ComboBoxText.new_with_entry()
        card.pack_start(self.users, False, False, 0)
        self.populate_users()

        card.pack_start(Gtk.Label(label="Пароль", xalign=0), False, False, 0)
        self.password = Gtk.Entry()
        self.password.set_visibility(False)
        self.password.set_activates_default(True)
        card.pack_start(self.password, False, False, 0)

        session_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        session_row.pack_start(Gtk.Label(label="Сеанс", xalign=0), True, True, 0)
        self.sessions = Gtk.ComboBoxText()
        self.populate_sessions()
        session_row.pack_end(self.sessions, False, False, 0)
        card.pack_start(session_row, False, False, 0)

        self.message = Gtk.Label(xalign=0)
        self.message.set_line_wrap(True)
        self.message.get_style_context().add_class("message")
        card.pack_start(self.message, False, False, 0)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        login = Gtk.Button(label="Войти")
        login.get_style_context().add_class("login")
        login.connect("clicked", lambda *_: self.login())
        buttons.pack_start(login, True, True, 0)
        guest = Gtk.Button(label="Гость")
        guest.get_style_context().add_class("secondary")
        guest.connect("clicked", lambda *_: self.login_guest())
        buttons.pack_start(guest, False, False, 0)
        create = Gtk.Button(label="Создать аккаунт")
        create.get_style_context().add_class("secondary")
        create.connect("clicked", lambda *_: self.create_account())
        buttons.pack_start(create, False, False, 0)
        card.pack_start(buttons, False, False, 4)
        self.window.set_default(login)
        self.password.grab_focus()

    def key_press(self, _window, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.login()
            return True
        return False

    def populate_users(self):
        self.users.remove_all()
        users = LightDM.UserList.get_instance().get_users()
        for user in users:
            name = user.get_name()
            display = user.get_real_name() or name
            self.users.append(name, display)
        if users:
            self.users.set_active(0)

    def populate_sessions(self):
        default = self.greeter.get_default_session_hint()
        active = 0
        for index, session in enumerate(LightDM.get_sessions()):
            key = session.get_key()
            self.sessions.append(key, session.get_name() or key)
            if key == default:
                active = index
        if self.sessions.get_model().iter_n_children(None):
            self.sessions.set_active(active)

    def show_prompt(self, _greeter, text, prompt_type):
        self.password_prompt = "password" in text.lower() or prompt_type == LightDM.PromptType.SECRET
        try:
            self.greeter.respond(self.password.get_text() if self.password_prompt else "")
        except Exception as error:
            self.message.set_text(str(error))

    def show_message(self, _greeter, text, _message_type):
        self.message.set_text(text)

    def authentication_complete(self, _greeter):
        if not self.login_clicked:
            return
        if not self.greeter.get_is_authenticated():
            self.message.set_text("Неверный пароль или вход запрещён.")
            self.password.set_text("")
            return
        try:
            self.greeter.start_session_sync(self.sessions.get_active_id() or None)
        except Exception as error:
            self.message.set_text(f"Не удалось запустить сеанс: {error}")

    def login(self, username=None, password=None):
        typed = self.users.get_child().get_text().strip()
        username = username or self.users.get_active_id() or typed
        if not username:
            self.message.set_text("Выберите пользователя.")
            return
        if password is not None:
            self.password.set_text(password)
        self.login_clicked = True
        self.message.set_text("Проверяю пароль…")
        try:
            if self.greeter.get_in_authentication():
                self.greeter.cancel_authentication()
            self.greeter.authenticate(username)
        except Exception as error:
            self.message.set_text(str(error))

    def login_guest(self):
        self.login_clicked = True
        self.message.set_text("Запускаю гостевой сеанс…")
        try:
            if self.greeter.get_in_authentication():
                self.greeter.cancel_authentication()
            self.greeter.authenticate_as_guest()
        except Exception as error:
            self.message.set_text(str(error))

    def create_account(self):
        dialog = Gtk.Dialog(title="Создать аккаунт YangerOS", transient_for=self.window, modal=True)
        dialog.add_button("Отмена", Gtk.ResponseType.CANCEL)
        dialog.add_button("Создать и войти", Gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_border_width(14)
        content.set_spacing(8)
        username = Gtk.Entry()
        username.set_placeholder_text("например, gamer")
        password = Gtk.Entry()
        password.set_visibility(False)
        password.set_placeholder_text("необязательно")
        blank = Gtk.CheckButton(label="Разрешить вход без пароля")
        blank.connect("toggled", lambda button: password.set_sensitive(not button.get_active()))
        for label, widget in (("Имя пользователя", username), ("Пароль", password)):
            content.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
            content.pack_start(widget, False, False, 0)
        content.pack_start(blank, False, False, 0)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            name = username.get_text().strip()
            secret = password.get_text()
            existing = {entry.pw_name for entry in pwd.getpwall()}
            if not USERNAME.fullmatch(name):
                self.message.set_text("Имя: латинские буквы, цифры, _ или -, начиная с буквы или _.")
            elif name in existing:
                self.message.set_text("Такой аккаунт уже существует.")
            elif not blank.get_active() and not secret:
                self.message.set_text("Введите пароль или включите вход без пароля.")
            else:
                ok, detail = self.create_user(name, secret if not blank.get_active() else None)
                if ok:
                    self.populate_users()
                    self.users.set_active_id(name)
                    self.password.set_text(secret)
                    self.login(name, secret)
                else:
                    self.message.set_text(detail)
        dialog.destroy()

    @staticmethod
    def create_user(name, password):
        result = subprocess.run(
            ["pkexec", "useradd", "-m", "-s", "/bin/bash", name],
            capture_output=True, text=True,
        )
        if result.returncode:
            return False, result.stderr.strip() or "Не удалось создать пользователя."
        command = ["pkexec", "chpasswd"] if password is not None else ["pkexec", "passwd", "-d", name]
        if password is None:
            result = subprocess.run(command, capture_output=True, text=True)
        else:
            result = subprocess.run(command, input=f"{name}:{password}\n", capture_output=True, text=True)
        if result.returncode:
            return False, result.stderr.strip() or "Пользователь создан, но пароль не удалось установить."
        return True, "Аккаунт создан. Выполняю вход…"

    def run(self):
        self.window.show_all()
        self.window.fullscreen()
        Gtk.main()


if __name__ == "__main__":
    YangerGreeter().run()
