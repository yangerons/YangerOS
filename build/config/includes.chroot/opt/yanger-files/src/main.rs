mod fs_ops;

use gtk::{gdk, gio, glib, prelude::*};
use std::{cell::RefCell, fs, io, path::{Path, PathBuf}, process::Command, rc::Rc, sync::mpsc, thread, time::Duration};

#[derive(Default)]
struct State {
    dir: PathBuf,
    history: Vec<PathBuf>,
    entries: Vec<(PathBuf, bool)>,
    clipboard: Option<PathBuf>,
}

struct App {
    window: gtk::Window,
    path: gtk::Entry,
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
        let mut rows: Vec<(PathBuf, bool, u64)> = read.flatten().map(|e| {
            let path = e.path();
            let meta = fs::metadata(&path).ok();
            let is_dir = meta.as_ref().is_some_and(|m| m.is_dir());
            (path, is_dir, meta.map_or(0, |m| m.len()))
        }).collect();
        rows.sort_by_cached_key(|r| (!r.1, r.0.to_string_lossy().to_lowercase()));

        self.model.clear();
        for (path, is_dir, size) in &rows {
            let icon = if *is_dir { "folder" } else { "text-x-generic" };
            let name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
            let size = if *is_dir { String::new() } else { fs_ops::size_text(*size) };
            self.model.insert_with_values(None, &[(0, &icon), (1, &name), (2, &size)]);
        }
        let mut s = self.state.borrow_mut();
        s.dir = dir.to_path_buf();
        s.entries = rows.into_iter().map(|r| (r.0, r.1)).collect();
        self.path.set_text(&dir.to_string_lossy());
        true
    }

    fn go(&self, dir: &Path) {
        let old = self.state.borrow().dir.clone();
        if self.show(dir) && old != dir {
            self.state.borrow_mut().history.push(old);
        }
    }

    fn back(&self) {
        let previous = self.state.borrow_mut().history.pop();
        if let Some(p) = previous {
            self.show(&p);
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
            Ok(mut child) => { thread::spawn(move || child.wait()); }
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
            self.check(fs_ops::child_path(&dir, &name).and_then(fs::create_dir));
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

fn button(bar: &gtk::Box, text: &str, app: &Rc<App>, action: fn(&Rc<App>)) {
    let b = gtk::Button::with_label(text);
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
    let css = gtk::CssProvider::new();
    if let Err(e) = css.load_from_data(include_bytes!("style.css")) {
        eprintln!("CSS: {e}");
    }
    if let Some(screen) = gdk::Screen::default() {
        gtk::StyleContext::add_provider_for_screen(&screen, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    }

    let model = gtk::ListStore::new(&[glib::Type::STRING; 3]);
    let view = gtk::TreeView::with_model(&model);
    let name = gtk::TreeViewColumn::new();
    name.set_title("Имя");
    name.set_expand(true);
    let icon = gtk::CellRendererPixbuf::new();
    gtk::prelude::TreeViewColumnExt::pack_start(&name, &icon, false);
    gtk::prelude::TreeViewColumnExt::add_attribute(&name, &icon, "icon-name", 0);
    let text = gtk::CellRendererText::new();
    gtk::prelude::TreeViewColumnExt::pack_start(&name, &text, true);
    gtk::prelude::TreeViewColumnExt::add_attribute(&name, &text, "text", 1);
    view.append_column(&name);
    let size = gtk::TreeViewColumn::new();
    size.set_title("Размер");
    let text = gtk::CellRendererText::new();
    gtk::prelude::TreeViewColumnExt::pack_start(&size, &text, false);
    gtk::prelude::TreeViewColumnExt::add_attribute(&size, &text, "text", 2);
    view.append_column(&size);

    let app = Rc::new(App {
        window: gtk::Window::new(gtk::WindowType::Toplevel),
        path: gtk::Entry::new(),
        view,
        model,
        state: RefCell::default(),
    });
    app.window.set_title("YangerFiles");
    app.window.set_default_size(900, 600);

    let toolbar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    toolbar.style_context().add_class("toolbar");
    button(&toolbar, "Назад", &app, |a| a.back());
    button(&toolbar, "Вверх", &app, |a| {
        let parent = a.state.borrow().dir.parent().map(Path::to_path_buf);
        if let Some(p) = parent {
            a.go(&p);
        }
    });
    button(&toolbar, "Обновить", &app, |a| a.refresh());
    button(&toolbar, "Создать папку", &app, |a| a.new_folder());
    toolbar.pack_start(&app.path, true, true, 0);

    let side = gtk::Box::new(gtk::Orientation::Vertical, 4);
    side.style_context().add_class("sidebar");
    let home = glib::home_dir();
    // Имена: системная папка XDG (если есть), английское, русское.
    for (title, xdg, names) in [
        ("Домашняя", None, None),
        ("Загрузки", Some(glib::UserDirectory::Downloads), Some(["Downloads", "Загрузки"])),
        ("Изображения", Some(glib::UserDirectory::Pictures), Some(["Pictures", "Изображения"])),
        ("Документы", Some(glib::UserDirectory::Documents), Some(["Documents", "Документы"])),
    ] {
        let b = gtk::Button::with_label(title);
        let app = app.clone();
        let home = home.clone();
        let system = xdg.and_then(glib::user_special_dir);
        b.connect_clicked(move |_| {
            let Some(names) = names else { return app.go(&home) };
            match quick_dir(&home, system.clone(), names) {
                Ok(dir) => app.go(&dir),
                Err(e) => app.error(&format!("Не удалось создать папку: {e}")),
            }
        });
        side.add(&b);
    }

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
    let right = gtk::Box::new(gtk::Orientation::Vertical, 0);
    right.add(&toolbar);
    right.pack_start(&scroll, true, true, 0);
    let root = gtk::Box::new(gtk::Orientation::Horizontal, 0);
    root.add(&side);
    root.pack_start(&right, true, true, 0);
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
