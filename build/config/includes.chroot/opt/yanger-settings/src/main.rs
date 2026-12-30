use gtk::{gdk, glib, prelude::*};
use std::{collections::HashSet, fs, path::PathBuf, process::Command};

fn css() {
    let provider = gtk::CssProvider::new();
    let _ = provider.load_from_data(include_bytes!("style.css"));
    if let Some(screen) = gdk::Screen::default() { gtk::StyleContext::add_provider_for_screen(&screen, &provider, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION); }
    if let Some(settings) = gtk::Settings::default() { settings.set_gtk_application_prefer_dark_theme(true); }
}

fn spawn(program: &str, args: &[&str]) -> Result<(), String> {
    Command::new(program).args(args).spawn().map(|_| ()).map_err(|e| format!("{program}: {e}"))
}

fn background(program: &str, args: &[&str]) -> Result<(), String> { spawn(program, args) }

fn terminal(command: &str) -> Result<(), String> { spawn("lxterminal", &["-e", "sh", "-c", command]) }

fn message(parent: &gtk::Window, title: &str, text: &str, error: bool) {
    let dialog = gtk::MessageDialog::new(Some(parent), gtk::DialogFlags::MODAL,
        if error { gtk::MessageType::Error } else { gtk::MessageType::Info }, gtk::ButtonsType::Close, title);
    dialog.set_secondary_text(Some(text)); dialog.run(); dialog.close();
}

fn page(title: &str, description: &str) -> gtk::Box {
    let root = gtk::Box::new(gtk::Orientation::Vertical, 12); root.set_border_width(22);
    let heading = gtk::Box::new(gtk::Orientation::Vertical, 4);
    let title_label = gtk::Label::new(Some(title)); title_label.set_xalign(0.0); title_label.style_context().add_class("page-title"); heading.pack_start(&title_label, false, false, 0);
    let desc = gtk::Label::new(Some(description)); desc.set_xalign(0.0); desc.set_line_wrap(true); desc.style_context().add_class("description"); heading.pack_start(&desc, false, false, 8); root.pack_start(&heading, false, false, 0);
    root
}

fn action_row(parent: &gtk::Box, title: &str, description: &str, button_text: &str, callback: impl Fn() + 'static) {
    let row = gtk::Box::new(gtk::Orientation::Horizontal, 12); row.style_context().add_class("setting-row");
    let labels = gtk::Box::new(gtk::Orientation::Vertical, 3);
    let name = gtk::Label::new(Some(title)); name.set_xalign(0.0); labels.pack_start(&name, false, false, 0);
    let desc = gtk::Label::new(Some(description)); desc.set_xalign(0.0); desc.set_line_wrap(true); desc.style_context().add_class("setting-description"); labels.pack_start(&desc, false, false, 0);
    row.pack_start(&labels, true, true, 0); let button = gtk::Button::with_label(button_text); button.connect_clicked(move |_| callback()); row.pack_end(&button, false, false, 0); parent.pack_start(&row, false, false, 0);
}

fn terminal_action(parent: &gtk::Window, command: &'static str) -> impl Fn() + 'static {
    let window = parent.clone(); move || if let Err(error) = terminal(command) { message(&window, "Команда", &error, true); }
}

fn build_system(parent: &gtk::Window) -> gtk::Box {
    let page = page("Система", "Экран, звук, уведомления, питание и контроль ресурсов.");
    action_row(&page, "Экран", "Список подключённых мониторов и режимов xrandr", "Настроить", terminal_action(parent, "xrandr --query; echo; read -r"));
    let window = parent.clone(); action_row(&page, "Звук", "Общая громкость и отдельные приложения", "Открыть", move || if let Err(e)=background("/usr/local/bin/yanger-mixer", &[]) { message(&window,"Звук",&e,true); });
    let window = parent.clone(); action_row(&page, "Уведомления", "Перезапустить лёгкий демон уведомлений", "Перезапустить", move || if let Err(e)=background("sh", &["-c", "pkill -x dunst 2>/dev/null || true; dunst >/dev/null 2>&1 &"]) { message(&window,"Уведомления",&e,true); });
    let window = parent.clone(); action_row(&page, "Питание", "Выключение, перезагрузка и блокировка", "Открыть", move || if let Err(e)=background("/usr/local/bin/yanger-powermenu", &[]) { message(&window,"Питание",&e,true); });
    let window = parent.clone(); action_row(&page, "Диспетчер задач", "Процессы, графики и использование памяти", "Открыть", move || if let Err(e)=background("/usr/local/bin/yanger-taskmgr", &[]) { message(&window,"Диспетчер задач",&e,true); });
    let window = parent.clone(); action_row(&page, "Пользователи", "Создать аккаунт для экрана входа LightDM", "Создать аккаунт", move || if let Err(e)=background("/usr/local/bin/yanger-create-account", &[]) { message(&window,"Пользователи",&e,true); });
    page
}

fn build_devices(parent: &gtk::Window) -> gtk::Box {
    let page = page("Устройства", "Мышь, клавиатура, принтеры и USB-устройства.");
    action_row(&page, "Мышь", "Устройства ввода и параметры указателя", "Показать", terminal_action(parent, "xinput list --short; echo; read -r"));
    action_row(&page, "Клавиатура", "Текущие раскладки US/RU/UA", "Показать", terminal_action(parent, "setxkbmap -query; echo; read -r"));
    action_row(&page, "Принтеры", "Системные принтеры и очереди печати", "Открыть", terminal_action(parent, "system-config-printer"));
    action_row(&page, "USB", "Подключённые USB-устройства", "Показать", terminal_action(parent, "lsusb; echo; read -r"));
    page
}

fn build_network(parent: &gtk::Window) -> gtk::Box {
    let page = page("Сеть и интернет", "NetworkManager управляет подключениями без фонового nm-applet.");
    action_row(&page, "Wi-Fi и Ethernet", "Подключения, IP-адреса и DNS", "Настроить", terminal_action(parent, "nm-connection-editor"));
    action_row(&page, "VPN", "Создание и редактирование VPN-подключений", "Настроить VPN", terminal_action(parent, "nm-connection-editor"));
    action_row(&page, "Состояние сети", "Активные подключения и устройства через nmcli", "Показать", terminal_action(parent, "nmcli connection show; echo; nmcli device status; echo; read -r"));
    page
}

fn wallpaper(parent: &gtk::Window) {
    let dialog = gtk::FileChooserDialog::with_buttons(Some("Выберите обои"), Some(parent), gtk::FileChooserAction::Open,
        &[("Отмена", gtk::ResponseType::Cancel), ("Открыть", gtk::ResponseType::Accept)]);
    let filter = gtk::FileFilter::new(); filter.set_name(Some("Изображения")); for pattern in ["*.png", "*.jpg", "*.jpeg", "*.bmp"] { filter.add_pattern(pattern); } dialog.add_filter(filter);
    if dialog.run() == gtk::ResponseType::Accept { if let Some(path) = dialog.filename() { let value = path.to_string_lossy().to_string(); let _ = background("sh", &["-c", &format!("pcmanfm --set-wallpaper={}", shell_quote(&value))]); } } dialog.close();
}

fn shell_quote(value: &str) -> String { format!("'{}'", value.replace('\'', "'\\''")) }

fn build_personalization(parent: &gtk::Window) -> gtk::Box {
    let page = page("Персонализация", "Windows 11 Dark: Picom, Tint2, тема и обои.");
    let effects = gtk::Box::new(gtk::Orientation::Vertical, 8); effects.style_context().add_class("card");
    let label = gtk::Label::new(Some("Эффекты окон и тени")); label.set_xalign(0.0); effects.pack_start(&label, false, false, 0);
    let apply = gtk::Button::with_label("Перезапустить Picom"); apply.style_context().add_class("accent"); let window = parent.clone(); apply.connect_clicked(move |_| { let result=background("sh", &["-c", "pkill -x picom 2>/dev/null || true; sleep .2; picom --config ~/.config/picom/picom.conf -b"]); if let Err(e)=result{message(&window,"Picom",&e,true)} }); effects.pack_start(&apply,false,false,0); page.pack_start(&effects,false,false,0);
    let window = parent.clone(); action_row(&page, "Панель Tint2", "Перезапустить нижнюю панель", "Применить", move || { let result=background("sh", &["-c", "pkill -x tint2 2>/dev/null || true; sleep .2; tint2 >/dev/null 2>&1 &"]); if let Err(e)=result{message(&window,"Tint2",&e,true)} });
    let window = parent.clone(); action_row(&page, "Темы и обои", "Выберите изображение рабочего стола", "Выбрать", move || wallpaper(&window));
    let window = parent.clone(); action_row(&page, "Игровой режим", "Отключить Picom и dunst для максимального FPS", "Переключить", move || { let result=background("sh", &["-c", "if pgrep -x picom >/dev/null; then pkill -x picom; pkill -x dunst; else dunst >/dev/null 2>&1 &; fi"]); if let Err(e)=result{message(&window,"Игровой режим",&e,true)} });
    page
}

fn build_applications(parent: &gtk::Window) -> gtk::Box {
    let page = page("Приложения", "Только реальные видимые desktop-программы из меню YangerOS.");
    let window = parent.clone(); action_row(&page, "Установленные программы", "Показать доступные приложения без NoDisplay=true", "Открыть список", move || show_applications(&window));
    let window = parent.clone(); action_row(&page, "Центр приложений", "Установка локальных Debian-пакетов через gdebi", "Открыть", move || if let Err(e)=background("gdebi", &[]) { message(&window,"Центр приложений",&e,true); });
    page
}

fn show_applications(parent: &gtk::Window) {
    let dialog = gtk::Dialog::with_buttons(Some("Установленные приложения"), Some(parent), gtk::DialogFlags::MODAL,
        &[("Закрыть", gtk::ResponseType::Close)]); dialog.set_default_size(650, 480);
    let list = gtk::ListBox::new(); let scroll = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE); scroll.add(&list); scroll.set_vexpand(true); dialog.content_area().pack_start(&scroll,true,true,10);
    let mut directories = vec![PathBuf::from("/usr/share/applications"), PathBuf::from("/usr/local/share/applications")];
    if let Ok(home) = std::env::var("HOME") { directories.push(PathBuf::from(home).join(".local/share/applications")); }
    if let Ok(users) = fs::read_dir("/home") { for user in users.flatten() { directories.push(user.path().join(".local/share/applications")); } }
    let mut files: Vec<PathBuf> = Vec::new();
    for directory in directories { if let Ok(entries)=fs::read_dir(directory) { for entry in entries.flatten() { let path=entry.path(); if path.extension().and_then(|v|v.to_str())==Some("desktop"){files.push(path)} } } }
    files.sort(); let mut seen = HashSet::new();
    for path in files { if !seen.insert(path.clone()) { continue; } if let Ok(text)=fs::read_to_string(&path) { let mut name=None; let mut application=false; let mut has_exec=false; let mut hidden=false; for line in text.lines(){ if let Some(v)=line.strip_prefix("Name[ru]="){name=Some(v)} else if let Some(v)=line.strip_prefix("Name="){if name.is_none(){name=Some(v)}} else if line.trim() == "Type=Application" {application=true} else if line.strip_prefix("Exec=").map(|v| !v.trim().is_empty()).unwrap_or(false) {has_exec=true} else if line.trim().eq_ignore_ascii_case("NoDisplay=true") || line.trim().eq_ignore_ascii_case("Hidden=true"){hidden=true} } if application && has_exec && !hidden { if let Some(value)=name { let row=gtk::Label::new(Some(value)); row.set_xalign(0.0); list.add(&row); } } } }
    dialog.show_all(); dialog.run(); dialog.close();
}

fn main() {
    if let Err(error)=gtk::init(){eprintln!("GTK: {error}");return} css();
    let window=gtk::Window::new(gtk::WindowType::Toplevel); window.set_title("Параметры YangerOS"); window.set_default_size(980,680); window.connect_delete_event(|_,_|{gtk::main_quit();gtk::glib::Propagation::Proceed});
    let root=gtk::Box::new(gtk::Orientation::Horizontal,0); let sidebar=gtk::Box::new(gtk::Orientation::Vertical,8); sidebar.set_size_request(190,-1);sidebar.style_context().add_class("sidebar");
    let brand=gtk::Label::new(Some("YangerOS\nПараметры"));brand.set_xalign(0.0);brand.style_context().add_class("brand");sidebar.pack_start(&brand,false,false,14);
    let categories=gtk::ListBox::new(); categories.set_selection_mode(gtk::SelectionMode::Single);sidebar.pack_start(&categories,true,true,0);
    let stack=gtk::Stack::new();stack.set_transition_type(gtk::StackTransitionType::Crossfade);stack.set_margin_start(20);root.pack_start(&sidebar,false,false,0);root.pack_start(&stack,true,true,0);window.add(&root);
    let pages=[("Система",build_system(&window)),("Устройства",build_devices(&window)),("Сеть и интернет",build_network(&window)),("Персонализация",build_personalization(&window)),("Приложения",build_applications(&window))];
    for (index,(name,content)) in pages.into_iter().enumerate(){let key=format!("page-{index}");let row=gtk::ListBoxRow::new();row.set_widget_name(&key);let label=gtk::Label::new(Some(name));label.set_xalign(0.0);label.style_context().add_class("category");row.add(&label);categories.add(&row);stack.add_named(&content,&key);}
    let stack_clone=stack.clone();categories.connect_row_selected(move |_,row|{if let Some(row)=row{let name=row.widget_name();stack_clone.set_visible_child_name(name.as_str());}});categories.select_row(categories.row_at_index(0).as_ref());window.show_all();gtk::main();
}
