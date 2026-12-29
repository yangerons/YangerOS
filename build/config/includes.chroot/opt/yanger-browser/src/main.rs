use gtk::prelude::*;
use gtk::{gdk, Box as GtkBox, Button, Entry, Label, ListBox, Notebook, Orientation, ScrolledWindow, Settings, Window, WindowType};
use webkit2gtk::{CacheModel, LoadEvent, WebContext, WebContextExt, WebView, WebViewExt};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::PathBuf;

const HOME_HTML: &str = r#"<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><style>
*{box-sizing:border-box;margin:0;padding:0}body{height:100vh;display:flex;align-items:center;justify-content:center;background:radial-gradient(circle at 50% 25%,#161922 0%,#0d0f14 72%);color:#f8fafc;font-family:Noto Sans,system-ui,sans-serif}.box{display:flex;flex-direction:column;align-items:center;padding:34px 40px;border-radius:var(--radius);background:var(--bg);border:1px solid #242938;box-shadow:0 20px 50px rgba(0,0,0,.34)}.clock{font-size:3.4rem;font-weight:700;color:#fff;margin-bottom:4px}.date{font-size:13px;color:#94a3b8;margin-bottom:20px;text-transform:capitalize}h1{font-size:1.4rem;margin-bottom:18px;letter-spacing:1px;text-transform:uppercase;color:#ef4444}.links{display:flex;flex-wrap:wrap;justify-content:center;gap:10px}.chip{padding:8px 16px;border-radius:calc(var(--radius) - 4px);background:#0d0f14;border:1px solid #242938;color:#e2e8f0;font-size:13px;text-decoration:none}.chip:hover{background:#242938;border-color:#ef4444}
</style></head><body><div class="box"><div class="clock" id="clk">00:00</div><div class="date" id="dt"></div><h1>Yanger Browser</h1><div class="links"><a class="chip" href="https://duckduckgo.com">DuckDuckGo</a><a class="chip" href="https://mail.google.com">Gmail</a><a class="chip" href="https://www.youtube.com">YouTube</a><a class="chip" href="https://drive.google.com">Диск</a></div></div><script>function tick(){var d=new Date();document.getElementById('clk').textContent=String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');document.getElementById('dt').textContent=d.toLocaleDateString('ru-RU',{weekday:'long',day:'numeric',month:'long'})}tick();setInterval(tick,10000)</script></body></html>"#;

fn data_dir() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    let dir = PathBuf::from(home).join(".local/share/yanger-browser");
    let _ = fs::create_dir_all(&dir);
    dir
}

fn history_path() -> PathBuf { data_dir().join("history.txt") }
fn config_path() -> PathBuf { data_dir().join("config.txt") }

fn append_history(url: &str) {
    if url.is_empty() || url.starts_with("about:") || url.starts_with("data:") { return; }
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(history_path()) {
        let _ = writeln!(file, "{url}");
    }
}

fn search_engine() -> String {
    fs::read_to_string(config_path()).ok()
        .and_then(|s| s.lines().next().map(str::trim).map(str::to_owned))
        .filter(|s| matches!(s.as_str(), "duckduckgo" | "google" | "startpage"))
        .unwrap_or_else(|| "duckduckgo".into())
}

fn encode_query(value: &str) -> String {
    value.bytes().map(|byte| match byte {
        b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => (byte as char).to_string(),
        _ => format!("%{byte:02X}"),
    }).collect()
}

fn normalize_url(raw: &str) -> String {
    let text = raw.trim();
    if text.is_empty() { return String::new(); }
    if text.starts_with("http://") || text.starts_with("https://") ||
       text.starts_with("file://") || text.starts_with("about:") ||
       text.starts_with("mailto:") { return text.into(); }
    if text.contains('.') && !text.contains(char::is_whitespace) { return format!("https://{text}"); }
    let query = encode_query(text);
    match search_engine().as_str() {
        "google" => format!("https://www.google.com/search?q={query}"),
        "startpage" => format!("https://www.startpage.com/do/search?q={query}"),
        _ => format!("https://duckduckgo.com/?q={query}"),
    }
}

fn home_html() -> String {
    let mut bg = "#0d0f14".to_string();
    let mut radius = "15px".to_string();
    let mut path = data_dir();
    path.push("theme.txt");
    if let Ok(value) = fs::read_to_string(path) {
        let mut parts = value.trim().split('|');
        if let Some(value) = parts.next().filter(|v| v.starts_with('#') && v.len() == 7) { bg = value.into(); }
        if let Some(value) = parts.next().filter(|v| v.ends_with("px")) { radius = value.into(); }
    }
    HOME_HTML.replace("var(--bg)", &bg).replace("var(--radius)", &radius)
}

fn current_webview(notebook: &Notebook) -> Option<WebView> {
    let page = notebook.current_page()?;
    notebook.nth_page(Some(page))?.downcast::<WebView>().ok()
}

fn create_tab(notebook: &Notebook, address: &Entry, url: Option<&str>) -> WebView {
    if let Some(context) = WebContext::default() { context.set_cache_model(CacheModel::WebBrowser); }
    let webview = WebView::new();
    // webkit2gtk 2.x has no WebView::set_background_color. Keep the widget
    // hidden until the first committed frame to avoid a white flash instead.
    webview.set_opacity(0.0);
    match url { Some(url) => webview.load_uri(&normalize_url(url)), None => webview.load_html(&home_html(), None) }

    let tab = GtkBox::new(Orientation::Horizontal, 6);
    let title = Label::new(Some("Новая вкладка"));
    let close = Button::with_label("×");
    close.set_relief(gtk::ReliefStyle::None);
    tab.pack_start(&title, true, true, 0);
    tab.pack_start(&close, false, false, 0);
    tab.show_all();

    let label = title.clone();
    webview.connect_title_notify(move |view| {
        if let Some(text) = view.title().filter(|text| !text.is_empty()) {
            label.set_text(&text.chars().take(28).collect::<String>());
        }
    });
    let address_bar = address.clone();
    webview.connect_load_changed(move |view, event| {
        if event == LoadEvent::Committed {
            view.set_opacity(1.0);
            if let Some(uri) = view.uri() { address_bar.set_text(uri.as_str()); append_history(uri.as_str()); }
        } else if matches!(event, LoadEvent::Finished | LoadEvent::Failed) {
            // Reveal failed pages too; an error must not leave an invisible tab.
            view.set_opacity(1.0);
        }
    });

    let notebook_clone = notebook.clone();
    let webview_clone = webview.clone();
    close.connect_clicked(move |_| {
        if notebook_clone.n_pages() > 1 {
            if let Some(page) = notebook_clone.page_num(&webview_clone) { notebook_clone.remove_page(Some(page)); }
        }
    });
    let page = notebook.append_page(&webview, Some(&tab));
    notebook.set_current_page(Some(page));
    webview.show();
    webview
}

fn show_history(parent: &Window, notebook: &Notebook) {
    let window = Window::new(WindowType::Toplevel);
    window.set_transient_for(Some(parent));
    window.set_title("История просмотров");
    window.set_default_size(560, 420);
    let root = GtkBox::new(Orientation::Vertical, 8);
    root.set_border_width(12);
    let scroll = ScrolledWindow::new(None::<&gtk::Adjustment>, None::<&gtk::Adjustment>);
    let list = ListBox::new();
    if let Ok(data) = fs::read_to_string(history_path()) {
        for line in data.lines().rev().take(150) {
            let label = Label::new(Some(line));
            label.set_xalign(0.0);
            list.add(&label);
        }
    }
    let nb = notebook.clone();
    let win = window.clone();
    list.connect_row_activated(move |_, row| {
        if let Some(label) = row.child().and_then(|child| child.downcast::<Label>().ok()) {
            if let Some(view) = current_webview(&nb) { view.load_uri(label.text().as_str()); }
            win.close();
        }
    });
    scroll.add(&list);
    let clear = Button::with_label("Очистить историю");
    let list_clone = list.clone();
    clear.connect_clicked(move |_| { let _ = fs::remove_file(history_path()); for child in list_clone.children() { list_clone.remove(&child); } });
    root.pack_start(&scroll, true, true, 0);
    root.pack_start(&clear, false, false, 0);
    window.add(&root);
    window.show_all();
}

fn show_settings(parent: &Window) {
    let window = Window::new(WindowType::Toplevel);
    window.set_transient_for(Some(parent));
    window.set_title("Настройки Yanger Browser");
    window.set_default_size(430, 330);
    let root = GtkBox::new(Orientation::Vertical, 10);
    root.set_border_width(16);
    let heading = Label::new(Some("Поисковая система и оформление"));
    heading.style_context().add_class("title");
    heading.set_xalign(0.0);
    root.pack_start(&heading, false, false, 0);
    for (title, engine) in [("DuckDuckGo (по умолчанию)", "duckduckgo"), ("Google", "google"), ("Startpage", "startpage")] {
        let button = Button::with_label(title);
        let key = engine.to_string();
        button.connect_clicked(move |_| { let _ = fs::write(config_path(), &key); });
        root.pack_start(&button, false, false, 0);
    }
    root.pack_start(&Label::new(Some("Цвет фона и скругление стартовой страницы")), false, false, 8);
    for (title, value) in [("Обсидиан", "#0d0f14|15px"), ("Графит", "#161922|10px"), ("Красный акцент", "#1a0d10|14px")] {
        let button = Button::with_label(title);
        let value = value.to_string();
        button.connect_clicked(move |_| { let mut path = data_dir(); path.push("theme.txt"); let _ = fs::write(path, &value); });
        root.pack_start(&button, false, false, 0);
    }
    window.add(&root);
    window.show_all();
}

fn main() {
    if let Err(error) = gtk::init() { eprintln!("GTK: {error}"); return; }
    if let Some(settings) = Settings::default() { settings.set_gtk_application_prefer_dark_theme(true); }
    let css = gtk::CssProvider::new();
    if let Err(error) = css.load_from_data(include_bytes!("style.css")) { eprintln!("CSS: {error}"); }
    if let Some(screen) = gdk::Screen::default() { gtk::StyleContext::add_provider_for_screen(&screen, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION); }

    let window = Window::new(WindowType::Toplevel);
    window.set_title("Yanger Browser");
    window.set_default_size(1180, 760);
    let root = GtkBox::new(Orientation::Vertical, 0);
    let toolbar = GtkBox::new(Orientation::Horizontal, 5);
    toolbar.style_context().add_class("toolbar");
    let back = Button::with_label("←");
    let forward = Button::with_label("→");
    let reload = Button::with_label("↻");
    let home = Button::with_label("⌂");
    let address = Entry::new();
    address.set_placeholder_text(Some("Поиск в DuckDuckGo или введите адрес…"));
    let history = Button::with_label("История");
    let settings = Button::with_label("Настройки");
    let new_tab = Button::with_label("+");
    for button in [&back, &forward, &reload, &home] { toolbar.pack_start(button, false, false, 0); }
    toolbar.pack_start(&address, true, true, 4);
    for button in [&history, &settings, &new_tab] { toolbar.pack_start(button, false, false, 0); }
    let notebook = Notebook::new();
    notebook.set_scrollable(true);
    root.pack_start(&toolbar, false, false, 0);
    root.pack_start(&notebook, true, true, 0);
    window.add(&root);
    create_tab(&notebook, &address, None);

    let nb = notebook.clone(); back.connect_clicked(move |_| if let Some(view) = current_webview(&nb) { view.go_back(); });
    let nb = notebook.clone(); forward.connect_clicked(move |_| if let Some(view) = current_webview(&nb) { view.go_forward(); });
    let nb = notebook.clone(); reload.connect_clicked(move |_| if let Some(view) = current_webview(&nb) { view.reload(); });
    let nb = notebook.clone(); let address_clone = address.clone();
    home.connect_clicked(move |_| {
        if let Some(view) = current_webview(&nb) {
            view.load_html(&home_html(), None);
            address_clone.set_text("");
        }
    });
    let nb = notebook.clone(); let address_clone = address.clone(); new_tab.connect_clicked(move |_| { create_tab(&nb, &address_clone, None); });
    let nb = notebook.clone(); address.connect_activate(move |entry| { let url = normalize_url(entry.text().as_str()); if !url.is_empty() { if let Some(view) = current_webview(&nb) { view.load_uri(&url); } } });
    let address_clone = address.clone();
    notebook.connect_switch_page(move |notebook, _, _| {
        if let Some(view) = current_webview(notebook) {
            let uri = view.uri().map(|value| value.to_string()).unwrap_or_default();
            address_clone.set_text(&uri);
        }
    });
    let nb = notebook.clone(); let parent = window.clone(); history.connect_clicked(move |_| show_history(&parent, &nb));
    let parent = window.clone(); settings.connect_clicked(move |_| show_settings(&parent));
    window.connect_delete_event(|_, _| { gtk::main_quit(); gtk::glib::Propagation::Stop });
    window.show_all();
    gtk::main();
}
