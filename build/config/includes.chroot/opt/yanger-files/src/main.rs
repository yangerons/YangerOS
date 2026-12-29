mod fs_ops;

use gtk::{gdk, gio, glib, gdk_pixbuf::Pixbuf, prelude::*};
use std::{cell::RefCell, fs, io, path::{Path, PathBuf}, process::Command, rc::Rc, sync::mpsc, thread, time::{Duration, UNIX_EPOCH}};

#[derive(Clone)]
struct Row {
    path: PathBuf,
    is_dir: bool,
    size: u64,
    modified: i64,
}

#[derive(Default)]
struct State {
    dir: PathBuf,
    history: Vec<PathBuf>,
    entries: Vec<(PathBuf, bool)>,
    forward: Vec<PathBuf>,
    all: Vec<Row>,
    clipboard: Option<PathBuf>,
}

struct App {
    window: gtk::Window,
    path: gtk::Entry,
    search: gtk::SearchEntry,
    status: gtk::Label,
    preview: gtk::Image,
    view: gtk::TreeView,
    model: gtk::ListStore,
    state: RefCell<State>,
}

impl App {
    fn error(&self, text: &str) {
        let d = gtk::MessageDialog::new(Some(&self.window), gtk::DialogFlags::MODAL,
            gtk::MessageType::Error, gtk::ButtonsType::Close, text);
        d.run();
        d.close();
    }

    fn check(&self, result: io::Result<()>) {
        if let Err(e) = result {
            self.error(&e.to_string());
        }
        self.refresh();
    }

    /// Показывает папку; при ошибке остаётся на прежней.
    fn show(&self, dir: &Path) -> bool {
        let read = match fs::read_dir(dir) {
            Ok(r) => r,
            Err(e) => {
                self.error(&format!("{}: {e}", dir.display()));
                return false;
            }
        };
        let mut rows: Vec<Row> = read.flatten().map(|e| {
            let path = e.path();
            let meta = fs::metadata(&path).ok();
            let modified = meta.as_ref().and_then(|m| m.modified().ok())
                .and_then(|t| t.duration_since(UNIX_EPOCH).ok()).map_or(0, |d| d.as_secs() as i64);
            Row { is_dir: meta.as_ref().is_some_and(|m| m.is_dir()), size: meta.map_or(0, |m| m.len()), modified, path }
        }).collect();
        rows.sort_by_cached_key(|r| (!r.is_dir, r.path.to_string_lossy().to_lowercase()));
        let changed = self.state.borrow().dir != dir;
        {
            let mut s = self.state.borrow_mut();
            s.dir = dir.to_path_buf();
            s.all = rows;
        }
        self.path.set_text(&dir.to_string_lossy());
        if changed {
            self.search.set_text("");
        }
        self.fill();
        true
    }

    /// Заполняет список с учётом поиска по текущей папке.
    fn fill(&self) {
        let query = self.search.text().to_lowercase();
        let name = |p: &Path| p.file_name().unwrap_or_default().to_string_lossy().into_owned();
        let rows: Vec<Row> = self.state.borrow().all.iter()
            .filter(|r| name(&r.path).to_lowercase().contains(&query)).cloned().collect();
        self.model.clear();
        self.state.borrow_mut().entries = rows.iter().map(|r| (r.path.clone(), r.is_dir)).collect();
        for r in &rows {
            let (icon, kind) = file_type(&r.path, r.is_dir);
            let date = glib::DateTime::from_unix_local(r.modified)
                .and_then(|d| d.format("%d.%m.%Y %H:%M")).map(|d| d.to_string()).unwrap_or_default();
            let size = if r.is_dir { String::new() } else { fs_ops::size_text(r.size) };
            self.model.insert_with_values(None,
                &[(0, &icon), (1, &name(&r.path)), (2, &date), (3, &kind), (4, &size)]);
        }
        self.update_status();
    }

    fn update_status(&self) {
        let selected = self.view.selection().count_selected_rows();
        let mut text = format!("Элементов: {}", self.model.iter_n_children(None));
        if selected > 0 {
            text.push_str(&format!("    Выбрано: {selected}"));
        }
        self.status.set_text(&text);
        self.update_preview();
    }

    fn update_preview(&self) {
        let Some(path) = self.selected() else {
            self.preview.set_from_pixbuf(None::<&Pixbuf>);
            return;
        };
        let is_image = path.extension().and_then(|ext| ext.to_str()).map(|ext| {
            matches!(ext.to_ascii_lowercase().as_str(), "png" | "jpg" | "jpeg" | "gif" | "bmp" | "webp")
        }).unwrap_or(false);
        if is_image {
            if let Ok(image) = Pixbuf::from_file_at_scale(&path, 170, 130, true) {
                self.preview.set_from_pixbuf(Some(&image));
                return;
            }
        }
        self.preview.set_from_pixbuf(None::<&Pixbuf>);
    }

    fn go(&self, dir: &Path) {
        let old = self.state.borrow().dir.clone();
        if self.show(dir) && old != dir {
            let mut s = self.state.borrow_mut();
            s.history.push(old);
            s.forward.clear();
        }
    }

    fn step(&self, back: bool) {
        let (target, old) = {
            let s = self.state.borrow();
            let stack = if back { &s.history } else { &s.forward };
            (stack.last().cloned(), s.dir.clone())
        };
        let Some(target) = target else { return };
        if self.show(&target) {
            let mut s = self.state.borrow_mut();
            let State { history, forward, .. } = &mut *s;
            let (from, to) = if back { (history, forward) } else { (forward, history) };
            from.pop();
            to.push(old);
        }
    }

    fn refresh(&self) {
        let dir = self.state.borrow().dir.clone();
        self.show(&dir);
    }

    fn selected(&self) -> Option<PathBuf> {
        let (rows, _) = self.view.selection().selected_rows();
        let i = *rows.first()?.indices().first()? as usize;
        self.state.borrow().entries.get(i).map(|e| e.0.clone())
    }

    fn open(&self, i: usize) {
        let entry = self.state.borrow().entries.get(i).cloned();
        let Some((path, is_dir)) = entry else { return };
        if is_dir {
            return self.go(&path);
        }
        let opener = if cfg!(windows) { "explorer" } else { "xdg-open" };
        match Command::new(opener).arg(&path).spawn() {
            Ok(_) => {}
            Err(e) => self.error(&format!("{opener}: {e}")),
        }
    }

    fn ask_name(&self, title: &str, initial: &str) -> Option<String> {
        let d = gtk::Dialog::with_buttons(Some(title), Some(&self.window), gtk::DialogFlags::MODAL,
            &[("Отмена", gtk::ResponseType::Cancel), ("Готово", gtk::ResponseType::Ok)]);
        let entry = gtk::Entry::new();
        entry.set_text(initial);
        entry.set_activates_default(true);
        d.set_default_response(gtk::ResponseType::Ok);
        d.content_area().add(&entry);
        d.show_all();
        let name = (d.run() == gtk::ResponseType::Ok).then(|| entry.text().to_string());
        d.close();
        name
    }

    fn new_folder(&self) {
        if let Some(name) = self.ask_name("Новая папка", "") {
            let dir = self.state.borrow().dir.clone();
            self.check(fs_ops::child_path(&dir, &name).and_then(|path| fs::create_dir(path)));
        }
    }

    fn rename(&self) {
        let Some(path) = self.selected() else { return };
        let old = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
        match self.ask_name("Переименовать", &old) {
            Some(name) if name != old => self.check(fs_ops::rename(&path, &name)),
            _ => {}
        }
    }

    /// Удаление идёт в корзину, а не безвозвратно.
    fn delete(&self) {
        let Some(path) = self.selected() else { return };
        let d = gtk::MessageDialog::new(Some(&self.window), gtk::DialogFlags::MODAL,
            gtk::MessageType::Question, gtk::ButtonsType::OkCancel,
            &format!("Переместить «{}» в корзину?", path.display()));
        let yes = d.run() == gtk::ResponseType::Ok;
        d.close();
        if yes {
            if let Err(e) = gio::File::for_path(&path).trash(gio::Cancellable::NONE) {
                self.error(&e.to_string());
            }
            self.refresh();
        }
    }

    /// Копирование в отдельном потоке, чтобы окно не зависало.
    fn paste(self: &Rc<Self>) {
        let (source, dir) = {
            let s = self.state.borrow();
            (s.clipboard.clone(), s.dir.clone())
        };
        let Some(source) = source else { return };
        self.window.set_sensitive(false);
        self.window.set_title("YangerFiles: копирование…");
        let (tx, rx) = mpsc::channel();
        thread::spawn(move || tx.send(fs_ops::paste(&source, &dir)));
        let app = self.clone();
        glib::timeout_add_local(Duration::from_millis(100), move || {
            let result = match rx.try_recv() {
                Err(mpsc::TryRecvError::Empty) => return glib::ControlFlow::Continue,
                Err(_) => Err(io::Error::other("копирование прервано")),
                Ok(r) => r,
            };
            app.window.set_sensitive(true);
            app.window.set_title("YangerFiles");
            app.check(result);
            glib::ControlFlow::Break
        });
    }
}

fn file_type(path: &Path, is_dir: bool) -> (&'static str, String) {
    if is_dir {
        return ("folder", "Папка с файлами".into());
    }
    let ext = path.extension().unwrap_or_default().to_string_lossy().to_lowercase();
    let icon = match ext.as_str() {
        "png" | "jpg" | "jpeg" | "gif" | "bmp" | "webp" | "svg" => "image-x-generic",
        "mp3" | "wav" | "flac" | "ogg" => "audio-x-generic",
        "mp4" | "mkv" | "avi" | "webm" | "mov" => "video-x-generic",
        "zip" | "7z" | "rar" | "gz" | "xz" | "tar" => "package-x-generic",
        "exe" | "msi" | "sh" | "appimage" => "application-x-executable",
        _ => "text-x-generic",
    };
    let kind = if ext.is_empty() { "Файл".into() } else { format!("Файл {}", ext.to_uppercase()) };
    (icon, kind)
}

fn column(view: &gtk::TreeView, title: &str, index: i32, width: i32) {
    let c = gtk::TreeViewColumn::new();
    gtk::prelude::TreeViewColumnExt::set_title(&c, title);
    gtk::prelude::TreeViewColumnExt::set_resizable(&c, true);
    gtk::prelude::TreeViewColumnExt::set_min_width(&c, width);
    let text = gtk::CellRendererText::new();
    gtk::prelude::TreeViewColumnExt::pack_start(&c, &text, true);
    gtk::prelude::TreeViewColumnExt::add_attribute(&c, &text, "text", index);
    view.append_column(&c);
}

#[derive(Clone)]
enum Place {
    Header,
    Fixed(PathBuf),
    Quick(Option<PathBuf>, [&'static str; 2]),
}

fn sidebar(app: &Rc<App>, home: &Path) -> gtk::TreeView {
    let store = gtk::TreeStore::new(&[glib::Type::STRING, glib::Type::STRING, glib::Type::U32]);
    let mut places = Vec::new();
    let mut add = |parent: Option<&gtk::TreeIter>, icon: &str, title: &str, place: Place| {
        let id = places.len() as u32;
        places.push(place);
        store.insert_with_values(parent, None, &[(0, &icon), (1, &title), (2, &id)])
    };
    let quick = add(None, "starred", "Быстрый доступ", Place::Header);
    use glib::UserDirectory as Dir;
    for (icon, title, xdg, names) in [
        ("user-desktop", "Рабочий стол", Dir::Desktop, ["Desktop", "Рабочий стол"]),
        ("folder-download", "Загрузки", Dir::Downloads, ["Downloads", "Загрузки"]),
        ("folder-documents", "Документы", Dir::Documents, ["Documents", "Документы"]),
        ("folder-pictures", "Изображения", Dir::Pictures, ["Pictures", "Изображения"]),
        ("folder-music", "Музыка", Dir::Music, ["Music", "Музыка"]),
        ("folder-videos", "Видео", Dir::Videos, ["Videos", "Видео"]),
    ] {
        add(Some(&quick), icon, title, Place::Quick(glib::user_special_dir(xdg), names));
    }
    let computer = add(None, "computer", "Этот компьютер", Place::Header);
    let drives: Vec<PathBuf> = if cfg!(windows) {
        (b'A'..=b'Z').map(|c| PathBuf::from(format!("{}:\\", c as char))).filter(|p| p.is_dir()).collect()
    } else {
        vec!["/".into()]
    };
    add(Some(&computer), "user-home", "Домашняя", Place::Fixed(home.to_path_buf()));
    for d in drives {
        add(Some(&computer), "drive-harddisk", &d.to_string_lossy(), Place::Fixed(d.clone()));
    }

    let tree = gtk::TreeView::with_model(&store);
    tree.set_headers_visible(false);
    tree.set_activate_on_single_click(true);
    let c = gtk::TreeViewColumn::new();
    let icon = gtk::CellRendererPixbuf::new();
    gtk::prelude::TreeViewColumnExt::pack_start(&c, &icon, false);
    gtk::prelude::TreeViewColumnExt::add_attribute(&c, &icon, "icon-name", 0);
    let text = gtk::CellRendererText::new();
    gtk::prelude::TreeViewColumnExt::pack_start(&c, &text, true);
    gtk::prelude::TreeViewColumnExt::add_attribute(&c, &text, "text", 1);
    tree.append_column(&c);
    tree.expand_all();

    let (app, home) = (app.clone(), home.to_path_buf());
    tree.connect_row_activated(move |_, path, _| {
        let Some(iter) = store.iter(path) else { return };
        let Ok(id) = store.value(&iter, 2).get::<u32>() else { return };
        match places.get(id as usize).cloned() {
            Some(Place::Fixed(dir)) => app.go(&dir),
            Some(Place::Quick(system, names)) => match quick_dir(&home, system, names) {
                Ok(dir) => app.go(&dir),
                Err(e) => app.error(&format!("Не удалось создать папку: {e}")),
            },
            _ => {}
        }
    });
    tree
}

fn button(bar: &gtk::Box, text: &str, app: &Rc<App>, action: fn(&Rc<App>)) {
    let b = if text.ends_with("-symbolic") {
        gtk::Button::from_icon_name(Some(text), gtk::IconSize::Button)
    } else {
        gtk::Button::with_label(text)
    };
    let app = app.clone();
    b.connect_clicked(move |_| action(&app));
    bar.add(&b);
}

fn context_menu(app: &Rc<App>, event: &gdk::EventButton) {
    let menu = gtk::Menu::new();
    let has_selection = app.selected().is_some();
    let has_clipboard = app.state.borrow().clipboard.is_some();
    let items: [(&str, bool, fn(&Rc<App>)); 4] = [
        ("Копировать", has_selection, |a| {
            let path = a.selected();
            a.state.borrow_mut().clipboard = path;
        }),
        ("Вставить", has_clipboard, |a| a.paste()),
        ("Переименовать", has_selection, |a| a.rename()),
        ("Удалить", has_selection, |a| a.delete()),
    ];
    for (text, enabled, action) in items {
        let item = gtk::MenuItem::with_label(text);
        item.set_sensitive(enabled);
        let app = app.clone();
        item.connect_activate(move |_| action(&app));
        menu.append(&item);
    }
    menu.set_attach_widget(Some(&app.view));
    menu.show_all();
    menu.popup_at_pointer(Some(event));
}

/// Возвращает существующую быструю папку, а если её нет, создаёт.
fn quick_dir(home: &Path, system: Option<PathBuf>, names: [&str; 2]) -> io::Result<PathBuf> {
    // XDG может указывать на саму домашнюю папку, когда каталог отключён.
    let system = system.filter(|p| p != home);
    let found = system.iter().cloned().chain(names.map(|n| home.join(n))).find(|p| p.is_dir());
    if let Some(dir) = found {
        return Ok(dir);
    }
    let dir = system.unwrap_or_else(|| home.join(names[0]));
    fs::create_dir_all(&dir)?;
    Ok(dir)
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

    let model = gtk::ListStore::new(&[glib::Type::STRING; 5]);
    let view = gtk::TreeView::with_model(&model);
    let name = gtk::TreeViewColumn::new();
    gtk::prelude::TreeViewColumnExt::set_title(&name, "Имя");
    gtk::prelude::TreeViewColumnExt::set_expand(&name, true);
    let icon = gtk::CellRendererPixbuf::new();
    gtk::prelude::TreeViewColumnExt::pack_start(&name, &icon, false);
    gtk::prelude::TreeViewColumnExt::add_attribute(&name, &icon, "icon-name", 0);
    let text = gtk::CellRendererText::new();
    gtk::prelude::TreeViewColumnExt::pack_start(&name, &text, true);
    gtk::prelude::TreeViewColumnExt::add_attribute(&name, &text, "text", 1);
    view.append_column(&name);
    column(&view, "Дата изменения", 2, 140);
    column(&view, "Тип", 3, 130);
    column(&view, "Размер", 4, 90);

    let app = Rc::new(App {
        window: gtk::Window::new(gtk::WindowType::Toplevel),
        path: gtk::Entry::new(),
        search: gtk::SearchEntry::new(),
        status: gtk::Label::new(None),
        preview: gtk::Image::new(),
        view,
        model,
        state: RefCell::default(),
    });
    app.window.set_title("YangerFiles");
    app.window.set_default_size(1100, 680);

    let nav = gtk::Box::new(gtk::Orientation::Horizontal, 4);
    nav.style_context().add_class("toolbar");
    button(&nav, "go-previous-symbolic", &app, |a| a.step(true));
    button(&nav, "go-next-symbolic", &app, |a| a.step(false));
    button(&nav, "go-up-symbolic", &app, |a| {
        let parent = a.state.borrow().dir.parent().map(Path::to_path_buf);
        if let Some(p) = parent {
            a.go(&p);
        }
    });
    nav.pack_start(&app.path, true, true, 4);
    button(&nav, "view-refresh-symbolic", &app, |a| a.refresh());
    app.search.set_placeholder_text(Some("Поиск в папке"));
    app.search.set_width_chars(24);
    nav.add(&app.search);

    let ribbon = gtk::Box::new(gtk::Orientation::Horizontal, 2);
    ribbon.style_context().add_class("ribbon");
    button(&ribbon, "Создать папку", &app, |a| a.new_folder());
    button(&ribbon, "Копировать", &app, |a| {
        let path = a.selected();
        a.state.borrow_mut().clipboard = path;
    });
    button(&ribbon, "Вставить", &app, |a| a.paste());
    button(&ribbon, "Переименовать", &app, |a| a.rename());
    button(&ribbon, "Удалить", &app, |a| a.delete());

    let home = glib::home_dir();
    let side = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE);
    side.style_context().add_class("sidebar");
    side.set_size_request(220, -1);
    side.add(&sidebar(&app, &home));
    app.preview.set_size_request(190, 150);
    app.preview.style_context().add_class("preview");

    let a = app.clone();
    app.search.connect_search_changed(move |_| a.fill());
    let a = app.clone();
    app.view.selection().connect_changed(move |_| a.update_status());

    let a = app.clone();
    app.path.connect_activate(move |e| a.go(Path::new(e.text().as_str())));
    let a = app.clone();
    app.view.connect_row_activated(move |_, path, _| {
        if let Some(&i) = path.indices().first() {
            a.open(i as usize);
        }
    });
    let a = app.clone();
    app.view.connect_button_press_event(move |view, event| {
        if event.button() != 3 {
            return glib::Propagation::Proceed;
        }
        let (x, y) = event.position();
        view.selection().unselect_all();
        if let Some((Some(path), ..)) = view.path_at_pos(x as i32, y as i32) {
            view.selection().select_path(&path);
        }
        context_menu(&a, event);
        glib::Propagation::Stop
    });

    let scroll = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE);
    scroll.add(&app.view);
    let middle = gtk::Box::new(gtk::Orientation::Horizontal, 0);
    middle.add(&side);
    middle.pack_start(&scroll, true, true, 0);
    middle.add(&app.preview);
    app.status.set_xalign(0.0);
    app.status.style_context().add_class("status");
    let root = gtk::Box::new(gtk::Orientation::Vertical, 0);
    root.add(&ribbon);
    root.add(&nav);
    root.pack_start(&middle, true, true, 0);
    root.add(&app.status);
    app.window.add(&root);

    // Во время копирования окно не закрывается, чтобы не оборвать запись.
    app.window.connect_delete_event(|w, _| {
        if !w.is_sensitive() {
            return glib::Propagation::Stop;
        }
        gtk::main_quit();
        glib::Propagation::Proceed
    });
    app.window.show_all();
    app.state.borrow_mut().dir = home.clone();
    app.show(&home);
    gtk::main();
}
