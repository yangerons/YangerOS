mod audio;

use audio::{Change, State, Target};
use gtk::{gdk, glib, prelude::*};
use std::{cell::Cell, collections::HashMap, rc::Rc, sync::mpsc, thread, time::{Duration, Instant}};

struct Row {
    root: gtk::Box,
    name: gtk::Label,
    mute: gtk::ToggleButton,
    scale: gtk::Scale,
    percent: gtk::Label,
    /// Пока true, сигналы вызваны обновлением, а не пользователем.
    syncing: Rc<Cell<bool>>,
    touched: Rc<Cell<Option<Instant>>>,
}

impl Row {
    fn new(target: Target, tx: &mpsc::Sender<(Target, Change)>) -> Row {
        let root = gtk::Box::new(gtk::Orientation::Vertical, 4);
        root.style_context().add_class("row");
        let name = gtk::Label::new(None);
        name.set_xalign(0.0);
        name.set_ellipsize(gtk::pango::EllipsizeMode::End);
        let mute = gtk::ToggleButton::with_label("Звук");
        mute.set_size_request(90, -1);
        let scale = gtk::Scale::with_range(gtk::Orientation::Horizontal, 0.0, 150.0, 1.0);
        scale.set_draw_value(false);
        scale.add_mark(100.0, gtk::PositionType::Bottom, None);
        let percent = gtk::Label::new(None);
        percent.set_width_chars(5);

        let line = gtk::Box::new(gtk::Orientation::Horizontal, 10);
        line.add(&mute);
        line.pack_start(&scale, true, true, 0);
        line.add(&percent);
        root.add(&name);
        root.add(&line);

        let syncing = Rc::new(Cell::new(false));
        let touched = Rc::new(Cell::new(None));
        let (s, t, p, send) = (syncing.clone(), touched.clone(), percent.clone(), tx.clone());
        scale.connect_value_changed(move |scale| {
            let v = scale.value().round() as u32;
            p.set_text(&format!("{v}%"));
            if !s.get() {
                t.set(Some(Instant::now()));
                let _ = send.send((target, Change::Volume(v)));
            }
        });
        let (s, t, send) = (syncing.clone(), touched.clone(), tx.clone());
        mute.connect_toggled(move |b| {
            b.set_label(if b.is_active() { "Без звука" } else { "Звук" });
            if !s.get() {
                t.set(Some(Instant::now()));
                let _ = send.send((target, Change::Mute(b.is_active())));
            }
        });
        Row { root, name, mute, scale, percent, syncing, touched }
    }

    fn update(&self, stream: &audio::Stream) {
        // Не дёргаем ползунок, пока пользователь его двигает.
        if self.touched.get().is_some_and(|t| t.elapsed() < Duration::from_millis(1200)) {
            return;
        }
        self.syncing.set(true);
        self.name.set_text(&stream.name);
        self.scale.set_value(stream.volume.min(150) as f64);
        self.percent.set_text(&format!("{}%", stream.volume));
        self.mute.set_active(stream.muted);
        self.syncing.set(false);
    }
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

    let window = gtk::Window::new(gtk::WindowType::Toplevel);
    window.set_title("Yanger Mixer");
    window.set_default_size(520, 560);
    let status = gtk::Label::new(Some("Подключаюсь к звуку…"));
    status.set_line_wrap(true);
    status.style_context().add_class("status");
    let list = gtk::Box::new(gtk::Orientation::Vertical, 8);
    let content = gtk::Box::new(gtk::Orientation::Vertical, 8);
    content.set_border_width(14);
    let heading = gtk::Label::new(Some("Микшер громкости"));
    heading.set_xalign(0.0);
    heading.style_context().add_class("title");
    content.add(&heading);
    content.add(&status);
    content.add(&list);
    let scroll = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE);
    scroll.add(&content);
    window.add(&scroll);
    window.connect_delete_event(|_, _| {
        gtk::main_quit();
        glib::Propagation::Proceed
    });

    let (command_tx, command_rx) = mpsc::channel();
    let (state_tx, state_rx) = mpsc::channel::<State>();
    thread::spawn(move || audio::worker(command_rx, state_tx));

    let mut rows: HashMap<Target, Row> = HashMap::new();
    let status_label = status.clone();
    glib::timeout_add_local(Duration::from_millis(100), move || {
        let Some(state) = state_rx.try_iter().last() else { return glib::ControlFlow::Continue };
        match state {
            Err(e) => {
                status_label.set_text(&e);
                status_label.show();
                list.hide();
            }
            Ok(streams) => {
                rows.retain(|target, row| {
                    let alive = streams.iter().any(|s| s.target == *target);
                    if !alive {
                        list.remove(&row.root);
                    }
                    alive
                });
                for stream in &streams {
                    let row = rows.entry(stream.target).or_insert_with(|| {
                        let row = Row::new(stream.target, &command_tx);
                        list.add(&row.root);
                        row.root.show_all();
                        row
                    });
                    row.update(stream);
                }
                status_label.set_text("Сейчас ни одно приложение не воспроизводит звук.");
                status_label.set_visible(streams.len() < 2);
                list.show();
            }
        }
        glib::ControlFlow::Continue
    });

    window.show_all();
    gtk::main();
}
