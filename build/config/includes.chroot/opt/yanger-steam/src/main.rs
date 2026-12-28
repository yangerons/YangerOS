#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod steam;

use gtk::{gdk, gdk_pixbuf::Pixbuf, glib, prelude::*};
use std::{sync::mpsc, thread, time::Duration};
use steam::{Data, Game};

fn label(text: &str, class: &str) -> gtk::Label {
    let l = gtk::Label::new(Some(text));
    l.set_xalign(0.0);
    l.set_line_wrap(true);
    l.style_context().add_class(class);
    l
}

fn page(stack: &gtk::Stack, name: &str, title: &str) -> gtk::Box {
    let b = gtk::Box::new(gtk::Orientation::Vertical, 8);
    b.set_border_width(24);
    b.add(&label(title, "title"));
    let scroll = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE);
    scroll.add(&b);
    stack.add_titled(&scroll, name, title);
    b
}

fn row(title: &str, note: &str, note_class: &str) -> gtk::Box {
    let r = gtk::Box::new(gtk::Orientation::Horizontal, 12);
    r.style_context().add_class("row");
    r.pack_start(&label(title, "name"), true, true, 0);
    r.add(&label(note, note_class));
    r
}

fn url_button(text: &str, url: String) -> gtk::Button {
    let b = gtk::Button::with_label(text);
    b.connect_clicked(move |_| steam::open_url(&url));
    b
}

fn game_row(g: &Game) -> gtk::Box {
    let r = row(&g.name, &format!("{:.1} ГБ", g.size as f64 / 1e9), "dim");
    r.add(&url_button("Играть", format!("steam://rungameid/{}", g.id)));
    r
}

fn home(p: &gtk::Box, data: &Data) {
    let mut recent: Vec<&Game> = data.games.iter().filter(|g| g.last_played > 0).collect();
    recent.sort_by_key(|g| std::cmp::Reverse(g.last_played));
    if let Some(g) = recent.first() {
        let b = url_button(&format!("Продолжить: {}", g.name), format!("steam://rungameid/{}", g.id));
        b.style_context().add_class("primary");
        p.add(&b);
    }
    p.add(&url_button("Открыть Steam", "steam://open/main".into()));
    p.add(&label("Последние игры", "dim"));
    if recent.is_empty() {
        p.add(&label("Запустите игру из библиотеки, и она появится здесь.", "dim"));
    }
    for g in recent.iter().take(5) {
        p.add(&game_row(g));
    }
}

fn friends(p: &gtk::Box, data: &Data) {
    let note = label("", "dim");
    p.add(&note);
    let list = gtk::Box::new(gtk::Orientation::Vertical, 8);
    p.add(&list);
    for f in &data.friends {
        list.add(&row(&f.name, "статус неизвестен", "dim"));
    }
    let key = std::env::var("STEAM_API_KEY").unwrap_or_default();
    if key.is_empty() || data.steam_id == 0 {
        note.set_text("Чтобы видеть статусы, задайте переменную STEAM_API_KEY и перезапустите.");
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
            list.foreach(|w| list.remove(w));
            for (name, status, online) in &all {
                list.add(&row(name, status, if *online { "online" } else { "dim" }));
            }
            list.show_all();
            glib::ControlFlow::Break
        }
    });
}

fn profile(p: &gtk::Box, data: &Data) {
    if let Some(Ok(pb)) = data.avatar.as_ref().map(|a| Pixbuf::from_file_at_scale(a, 128, 128, true)) {
        let img = gtk::Image::from_pixbuf(Some(&pb));
        img.set_halign(gtk::Align::Start);
        p.add(&img);
    }
    let nick = if data.nick.is_empty() { "Пользователь не найден" } else { &data.nick };
    p.add(&label(nick, "title"));
    let size: u64 = data.games.iter().map(|g| g.size).sum();
    for (name, value) in [
        ("Установлено игр", data.games.len().to_string()),
        ("Занято на диске", format!("{:.1} ГБ", size as f64 / 1e9)),
        ("Наиграно", format!("{} ч", data.minutes / 60)),
        ("Друзей в локальном кэше", data.friends.len().to_string()),
    ] {
        p.add(&row(name, &value, "dim"));
    }
}

fn main() {
    if let Err(e) = gtk::init() {
        eprintln!("GTK: {e}");
        return;
    }
    let css = gtk::CssProvider::new();
    if let Err(e) = css.load_from_data(include_bytes!("style.css")) {
        eprintln!("CSS: {e}");
    }
    if let Some(screen) = gdk::Screen::default() {
        gtk::StyleContext::add_provider_for_screen(&screen, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    }

    let data = steam::load();
    let window = gtk::Window::new(gtk::WindowType::Toplevel);
    window.set_title("YangerSteam");
    window.set_default_size(900, 600);

    let stack = gtk::Stack::new();
    let h = page(&stack, "home", "Главное меню");
    let lib = page(&stack, "library", "Библиотека");
    let fr = page(&stack, "friends", "Друзья");
    let pr = page(&stack, "profile", "Профиль");

    if !data.found {
        h.add(&label("Steam не найден. Укажите его папку в переменной STEAM_DIR.", "online"));
    }
    home(&h, &data);
    if data.games.is_empty() {
        lib.add(&label("Установленных игр не найдено.", "dim"));
    }
    for g in &data.games {
        lib.add(&game_row(g));
    }
    friends(&fr, &data);
    profile(&pr, &data);

    let side = gtk::StackSidebar::new();
    side.set_stack(&stack);
    let root = gtk::Box::new(gtk::Orientation::Horizontal, 0);
    root.add(&side);
    root.pack_start(&stack, true, true, 0);
    window.add(&root);
    window.connect_delete_event(|_, _| {
        gtk::main_quit();
        glib::Propagation::Proceed
    });
    window.show_all();
    gtk::main();
}
