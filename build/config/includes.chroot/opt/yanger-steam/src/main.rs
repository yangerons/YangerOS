#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod steam;

use gtk::{gdk, gdk_pixbuf::Pixbuf, glib, prelude::*};
use std::{sync::mpsc, thread, time::Duration};
use std::{cell::Cell, path::Path, rc::Rc};
use steam::{Data, Game};

fn label(text: &str, class: &str) -> gtk::Label {
    let l = gtk::Label::new(Some(text));
    l.set_xalign(0.0);
    l.set_line_wrap(true);
    l.style_context().add_class(class);
    l
}

fn row(title: &str, note: &str, note_class: &str) -> gtk::Box {
    let r = gtk::Box::new(gtk::Orientation::Horizontal, 12);
    r.style_context().add_class("row");
    r.pack_start(&label(title, "name"), true, true, 0);
    r.add(&label(note, note_class));
    r
}

fn friends(p: &gtk::Box, data: &Data) {
    let open = gtk::Button::with_label("Открыть друзей в Steam");
    open.set_halign(gtk::Align::Start);
    open.connect_clicked(|_| steam::open_url("steam://open/friends"));
    p.add(&open);
    let note = label("", "dim");
    p.add(&note);
    let list = gtk::Box::new(gtk::Orientation::Vertical, 8);
    p.add(&list);
    for f in &data.friends {
        list.add(&row(&f.name, "статус неизвестен", "dim"));
    }
    let key = std::env::var("STEAM_API_KEY").unwrap_or_default();
    if key.is_empty() || data.steam_id == 0 {
        note.set_text(if data.found {
            "Кто сейчас в сети, видно в окне друзей Steam."
        } else {
            "Steam не найден. Установите его и войдите в аккаунт."
        });
        return;
    }
    note.set_text("Загружаю статусы…");
    let (tx, rx) = mpsc::channel();
    let id = data.steam_id;
    thread::spawn(move || tx.send(steam::fetch_statuses(&key, id)));
    glib::timeout_add_local(Duration::from_millis(200), move || match rx.try_recv() {
        Err(mpsc::TryRecvError::Empty) => glib::ControlFlow::Continue,
        Err(_) => glib::ControlFlow::Break,
        Ok(Err(e)) => {
            note.set_text(&format!("Статусы не загружены: {e}"));
            glib::ControlFlow::Break
        }
        Ok(Ok(all)) => {
            note.set_text(&format!("В сети: {} из {}", all.iter().filter(|f| f.2).count(), all.len()));
            for child in list.children() {
                list.remove(&child);
            }
            for (name, status, online) in &all {
                list.add(&row(name, status, if *online { "online" } else { "dim" }));
            }
            list.show_all();
            glib::ControlFlow::Break
        }
    });
}

fn page(stack: &gtk::Stack, name: &str) -> gtk::Box {
    let b = gtk::Box::new(gtk::Orientation::Vertical, 8);
    b.set_border_width(24);
    let scroll = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE);
    scroll.add(&b);
    stack.add_named(&scroll, name);
    b
}

fn play(root: &Path, id: u32) {
    let exe = if cfg!(windows) { root.join("steam.exe") } else { "steam".into() };
    let url = format!("steam://rungameid/{id}");
    if let Err(e) = steam::command(&exe.to_string_lossy()).args(["-silent", &url]).spawn() {
        eprintln!("Не удалось запустить Steam: {e}");
    }
}

/// Пароль и QR-код вводятся только в окне самого Steam: оболочка их не видит.
fn open_login(root: &Path) {
    let exe = if cfg!(windows) { root.join("steam.exe") } else { "steam".into() };
    if let Err(e) = steam::command(&exe.to_string_lossy()).spawn() {
        eprintln!("Не удалось открыть Steam: {e}");
    }
}

fn details(g: &Game) -> String {
    let done = match g.achievements {
        Some((a, t)) if t > 0 => format!("{a} из {t}"),
        _ => "нет данных".into(),
    };
    format!("Время в игре: {:.1} ч\nДостижения: {done}\nРазмер на диске: {:.1} ГБ",
        g.minutes as f64 / 60.0, g.size as f64 / 1e9)
}

fn card(g: &Game) -> gtk::Box {
    let b = gtk::Box::new(gtk::Orientation::Vertical, 6);
    b.style_context().add_class("card");
    let image = match g.cover.as_ref().and_then(|p| Pixbuf::from_file_at_scale(p, 120, 180, false).ok()) {
        Some(pb) => gtk::Image::from_pixbuf(Some(&pb)),
        None => gtk::Image::from_icon_name(Some("applications-games"), gtk::IconSize::Dialog),
    };
    image.set_size_request(120, 180);
    b.add(&image);
    let name = gtk::Label::new(Some(&g.name));
    name.set_ellipsize(gtk::pango::EllipsizeMode::End);
    name.set_max_width_chars(14);
    b.add(&name);
    b
}

fn library(data: Rc<Data>) -> gtk::Box {
    let search = gtk::SearchEntry::new();
    search.set_placeholder_text(Some("Поиск"));
    let list = gtk::ListBox::new();
    for g in &data.games {
        let l = label(&g.name, "game");
        l.set_line_wrap(false);
        l.set_ellipsize(gtk::pango::EllipsizeMode::End);
        list.add(&l);
    }
    let d = data.clone();
    let s = search.clone();
    list.set_filter_func(Some(Box::new(move |row| {
        let query = s.text().to_lowercase();
        d.games.get(row.index() as usize).is_some_and(|g| g.name.to_lowercase().contains(&query))
    })));
    let l = list.clone();
    search.connect_search_changed(move |_| l.invalidate_filter());

    let left = gtk::Box::new(gtk::Orientation::Vertical, 6);
    left.style_context().add_class("sidebar");
    left.set_size_request(260, -1);
    left.add(&search);
    let scroll = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE);
    scroll.add(&list);
    left.pack_start(&scroll, true, true, 0);

    let banner = gtk::Image::new();
    let title = label(if data.found { "Установленных игр не найдено" } else { "Steam не найден" }, "title");
    let info = label("", "dim");
    let button = gtk::Button::with_label("ИГРАТЬ");
    button.style_context().add_class("play");
    button.set_halign(gtk::Align::Start);
    button.set_sensitive(false);
    let right = gtk::Box::new(gtk::Orientation::Vertical, 14);
    right.set_border_width(20);
    right.add(&banner);
    right.add(&title);
    right.add(&button);
    right.add(&info);
    info.style_context().add_class("stats");

    // Карточки всех игр: щелчок выбирает игру в списке слева.
    let grid = gtk::FlowBox::new();
    grid.set_max_children_per_line(8);
    grid.set_column_spacing(10);
    grid.set_row_spacing(10);
    grid.set_homogeneous(true);
    grid.set_valign(gtk::Align::Start);
    grid.set_selection_mode(gtk::SelectionMode::None);
    for g in &data.games {
        grid.add(&card(g));
    }
    let l = list.clone();
    grid.connect_child_activated(move |_, child| {
        l.select_row(l.row_at_index(child.index()).as_ref());
    });
    right.add(&label("Все игры", "section"));
    right.add(&grid);

    let current = Rc::new(Cell::new(0));
    let (c, d) = (current.clone(), data.clone());
    button.connect_clicked(move |_| play(&d.root, c.get()));
    let d = data.clone();
    list.connect_row_selected(move |_, row| {
        let Some(g) = row.and_then(|r| d.games.get(r.index() as usize)) else { return };
        current.set(g.id);
        let pixbuf = g.banner.as_ref().and_then(|p| Pixbuf::from_file_at_scale(p, 640, 300, true).ok());
        banner.set_from_pixbuf(pixbuf.as_ref());
        banner.set_visible(pixbuf.is_some());
        title.set_text(&g.name);
        info.set_text(&details(g));
        button.set_sensitive(true);
    });
    if let Some(row) = list.row_at_index(0) {
        list.select_row(Some(&row));
    }

    let detail_scroll = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE);
    detail_scroll.add(&right);
    let root = gtk::Box::new(gtk::Orientation::Horizontal, 0);
    root.add(&left);
    root.pack_start(&detail_scroll, true, true, 0);
    root
}

fn profile(p: &gtk::Box, data: &Data) {
    if let Some(Ok(pb)) = data.avatar.as_ref().map(|a| Pixbuf::from_file_at_scale(a, 128, 128, true)) {
        let img = gtk::Image::from_pixbuf(Some(&pb));
        img.set_halign(gtk::Align::Start);
        p.add(&img);
    }
    p.add(&label(&data.nick, "title"));
    let minutes: u64 = data.games.iter().map(|g| g.minutes).sum();
    p.add(&row("Установлено игр", &data.games.len().to_string(), "dim"));
    p.add(&row("Наиграно в установленных", &format!("{} ч", minutes / 60), "dim"));
}

fn nav(bar: &gtk::Box, text: &str, class: &str, action: impl Fn() + 'static) -> gtk::Button {
    let b = gtk::Button::with_label(text);
    b.style_context().add_class(class);
    b.connect_clicked(move |_| action());
    bar.add(&b);
    b
}

fn main() {
    if let Err(e) = gtk::init() {
        eprintln!("GTK: {e}");
        return;
    }
    if let Some(settings) = gtk::Settings::default() {
        settings.set_gtk_application_prefer_dark_theme(true);
    }
    let css = gtk::CssProvider::new();
    if let Err(e) = css.load_from_data(include_bytes!("style.css")) {
        eprintln!("CSS: {e}");
    }
    if let Some(screen) = gdk::Screen::default() {
        gtk::StyleContext::add_provider_for_screen(&screen, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    }

    let data = Rc::new(steam::load());
    let window = gtk::Window::new(gtk::WindowType::Toplevel);
    window.set_title("YangerSteam");
    window.set_default_size(1100, 700);

    let stack = gtk::Stack::new();
    stack.add_named(&library(data.clone()), "library");
    friends(&page(&stack, "friends"), &data);
    profile(&page(&stack, "profile"), &data);

    let top = gtk::Box::new(gtk::Orientation::Horizontal, 4);
    top.style_context().add_class("topbar");
    let tab = |name: &'static str| {
        let s = stack.clone();
        move || s.set_visible_child_name(name)
    };
    nav(&top, "МАГАЗИН", "nav", || steam::open_url("steam://store"));
    nav(&top, "БИБЛИОТЕКА", "nav", tab("library"));
    nav(&top, "СООБЩЕСТВО", "nav", || steam::open_url("steam://openurl/https://steamcommunity.com"));
    nav(&top, "ПРОФИЛЬ", "nav", tab("profile"));

    let right = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    let nick = if data.nick.is_empty() { "Не в аккаунте" } else { &data.nick };
    right.add(&label(nick, "nick"));
    // Баланс локально не хранится: кнопка открывает страницу аккаунта.
    nav(&right, "Баланс", "small", || steam::open_url("steam://openurl/https://store.steampowered.com/account/"));
    nav(&right, "Уведомления", "small", || steam::open_url("steam://openurl/https://steamcommunity.com/my/notifications"));
    nav(&right, "Друзья", "small", tab("friends"));
    let d = data.clone();
    nav(&right, "Войти через Steam", "small", move || open_login(&d.root));
    top.pack_end(&right, false, false, 0);

    let root = gtk::Box::new(gtk::Orientation::Vertical, 0);
    root.add(&top);
    root.pack_start(&stack, true, true, 0);
    window.add(&root);
    window.connect_delete_event(|_, _| {
        gtk::main_quit();
        glib::Propagation::Proceed
    });
    window.show_all();
    stack.set_visible_child_name("library");
    gtk::main();
}
