use gtk::prelude::*;
use gtk::{Box as GtkBox, Button, Entry, Label, ListBox, Notebook, Orientation, ScrolledWindow, Settings, Window, WindowType};
use webkit2gtk::{CacheModel, LoadEvent, WebContext, WebContextExt, WebView, WebViewExt};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::PathBuf;

const HOME_HTML: &str = r#"<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    height: 100vh; display: flex; flex-direction: column;
    align-items: center; justify-content: center;
    background: radial-gradient(circle at 50% 25%, #1f2436 0%, #0d0f14 75%);
    color: #e8eaed; font-family: system-ui, sans-serif;
  }
  .box {
    display: flex; flex-direction: column; align-items: center;
    padding: 34px 40px; border-radius: 20px;
    background: rgba(20, 23, 31, 0.72); border: 1px solid rgba(255,255,255,0.08);
    box-shadow: 0 20px 50px rgba(0,0,0,0.45);
  }
  .clock { font-size: 3.4rem; font-weight: 700; color: #fff; margin-bottom: 4px; }
  .date { font-size: 13px; color: #9aa0a6; margin-bottom: 20px; text-transform: capitalize; }
  h1 {
    font-size: 1.4rem; margin-bottom: 18px; letter-spacing: 1px; text-transform: uppercase;
    color: #ff6b4a;
  }
  .links { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; }
  .chip {
    padding: 8px 16px; border-radius: 18px; background: rgba(255,255,255,0.06);
    border: 1px solid rgba(255,255,255,0.1); color: #e2e8f0; font-size: 13px;
    text-decoration: none;
  }
  .chip:hover { background: rgba(255,107,74,0.22); border-color: #ff6b4a; }
</style>
</head>
<body>
  <div class="box">
    <div class="clock" id="clk">00:00</div>
    <div class="date" id="dt"></div>
    <h1>Yanger Browser</h1>
    <div class="links">
      <a class="chip" href="https://mail.google.com">Gmail</a>
      <a class="chip" href="https://classroom.google.com">Classroom</a>
      <a class="chip" href="https://www.youtube.com">YouTube</a>
      <a class="chip" href="https://drive.google.com">Диск</a>
      <a class="chip" href="https://accounts.google.com/AccountChooser">Аккаунты</a>
    </div>
  </div>
<script>
  function tick() {
    var d = new Date();
    document.getElementById('clk').textContent =
      String(d.getHours()).padStart(2,'0') + ':' + String(d.getMinutes()).padStart(2,'0');
    document.getElementById('dt').textContent =
      d.toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' });
  }
  tick(); setInterval(tick, 10000);
</script>
</body>
</html>"#;

fn history_path() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".to_string());
    let dir = PathBuf::from(home).join(".local/share/yanger-browser");
    let _ = fs::create_dir_all(&dir);
    dir.join("history.txt")
}

fn save_history(url: &str) {
    if url.is_empty() || url.starts_with("about:") {
        return;
    }
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(history_path()) {
        let _ = writeln!(f, "{}", url);
    }
}

fn config_path() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".to_string());
    let mut path = PathBuf::from(home);
    path.push(".local/share/yanger-browser");
    fs::create_dir_all(&path).ok();
    path.push("config.txt");
    path
}

fn load_search_engine() -> String {
    fs::read_to_string(config_path())
        .ok()
        .and_then(|s| s.lines().next().map(|l| l.trim().to_string()))
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "duckduckgo".to_string())
}

fn save_search_engine(engine: &str) {
    let _ = fs::write(config_path(), engine);
}

fn normalize_url(raw: &str) -> String {
    let t = raw.trim();
    if t.is_empty() {
        return String::new();
    }
    if t.starts_with("http://") || t.starts_with("https://") {
        t.to_string()
    } else if t.contains('.') && !t.contains(' ') {
        format!("https://{}", t)
    } else {
        let q = t.replace(' ', "+");
        match load_search_engine().as_str() {
            "google" => format!("https://www.google.com/search?q={}", q),
            "startpage" => format!("https://www.startpage.com/do/search?q={}", q),
            _ => format!("https://duckduckgo.com/?q={}", q),
        }
    }
}

fn get_history_path() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".to_string());
    let mut path = PathBuf::from(home);
    path.push(".local/share/yanger-browser");
    fs::create_dir_all(&path).ok();
    path.push("history.txt");
    path
}

fn append_to_history(entry: &str) {
    if entry.is_empty() {
        return;
    }
    let path = get_history_path();
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
    {
        let _ = writeln!(file, "{}", entry);
    }
}

fn create_tab(notebook: &Notebook, url: Option<&str>) -> WebView {
    if let Some(ctx) = WebContext::default() {
        ctx.set_cache_model(CacheModel::DocumentViewer);
    }
    let wv = WebView::new();
    if let Some(u) = url {
        wv.load_uri(&normalize_url(u));
    } else {
        wv.load_html(HOME_HTML, None);
    }

    let tab_box = GtkBox::new(Orientation::Horizontal, 6);
    let label = Label::new(Some("Вкладка"));
    let close_btn = Button::with_label("×");
    close_btn.set_relief(gtk::ReliefStyle::None);
    tab_box.pack_start(&label, true, true, 0);
    tab_box.pack_start(&close_btn, false, false, 0);
    tab_box.show_all();

    let nb = notebook.clone();
    let wv_c = wv.clone();
    close_btn.connect_clicked(move |_| {
        if nb.n_pages() > 1 {
            if let Some(idx) = nb.page_num(&wv_c) {
                nb.remove_page(Some(idx));
            }
        }
    });

    // Сохраняем в историю только при подтверждении перехода
    let wv_hist = wv.clone();
    wv_hist.connect_load_changed(|wv, ev| {
        if ev == LoadEvent::Committed {
            if let Some(uri) = wv.uri() {
                if !uri.starts_with("about:") && !uri.starts_with("data:") {
                    append_to_history(&uri);
                }
            }
        }
    });

    let page_num = notebook.append_page(&wv, Some(&tab_box));
    wv.show();
    notebook.set_current_page(Some(page_num));
    wv
}

fn current_webview(notebook: &Notebook) -> Option<WebView> {
    let page = notebook.current_page()?;
    let widget = notebook.nth_page(Some(page))?;
    widget.downcast::<WebView>().ok()
}

fn main() {
    gtk::init().expect("GTK init failed");
    if let Some(s) = Settings::default() {
        s.set_gtk_application_prefer_dark_theme(true);
    }

    let win = Window::new(WindowType::Toplevel);
    win.set_title("YangerBrowser");
    win.set_default_size(1100, 720);
    win.set_resizable(true);
    win.connect_delete_event(|_, _| {
        gtk::main_quit();
        gtk::glib::Propagation::Stop
    });

    let vbox = GtkBox::new(Orientation::Vertical, 0);
    let toolbar = GtkBox::new(Orientation::Horizontal, 4);
    toolbar.set_margin_top(4);
    toolbar.set_margin_bottom(4);
    toolbar.set_margin_start(6);
    toolbar.set_margin_end(6);

    let btn_back = Button::with_label("←");
    let btn_fwd = Button::with_label("→");
    let btn_rel = Button::with_label("↻");
    let btn_home = Button::with_label("⌂");
    let entry = Entry::new();
    entry.set_placeholder_text(Some("Поиск в Google или введите URL..."));
    let btn_hist = Button::with_label("🕒");
    let btn_set = Button::with_label("≡");
    let btn_new = Button::with_label("+");

    toolbar.pack_start(&btn_back, false, false, 0);
    toolbar.pack_start(&btn_fwd, false, false, 0);
    toolbar.pack_start(&btn_rel, false, false, 0);
    toolbar.pack_start(&btn_home, false, false, 0);
    toolbar.pack_start(&entry, true, true, 4);
    toolbar.pack_start(&btn_hist, false, false, 0);
    toolbar.pack_start(&btn_set, false, false, 0);
    toolbar.pack_start(&btn_new, false, false, 0);

    let notebook = Notebook::new();
    notebook.set_scrollable(true);

    vbox.pack_start(&toolbar, false, false, 0);
    vbox.pack_start(&notebook, true, true, 0);
    win.add(&vbox);

    create_tab(&notebook, None);

    let nb = notebook.clone();
    btn_back.connect_clicked(move |_| {
        if let Some(wv) = current_webview(&nb) { wv.go_back(); }
    });
    let nb = notebook.clone();
    btn_fwd.connect_clicked(move |_| {
        if let Some(wv) = current_webview(&nb) { wv.go_forward(); }
    });
    let nb = notebook.clone();
    btn_rel.connect_clicked(move |_| {
        if let Some(wv) = current_webview(&nb) { wv.reload(); }
    });
    let nb = notebook.clone();
    btn_home.connect_clicked(move |_| {
        if let Some(wv) = current_webview(&nb) { wv.load_html(HOME_HTML, None); }
    });
    let nb = notebook.clone();
    btn_new.connect_clicked(move |_| {
        create_tab(&nb, None);
    });
    let nb = notebook.clone();
    entry.connect_activate(move |e| {
        let u = normalize_url(&e.text());
        if !u.is_empty() {
            save_history(&u);
            if let Some(wv) = current_webview(&nb) {
                wv.load_uri(&u);
            }
        }
    });

    let nb = notebook.clone();
    btn_hist.connect_clicked(move |_| {
        let hwin = Window::new(WindowType::Toplevel);
        hwin.set_title("История просмотров");
        hwin.set_default_size(520, 420);
        let hvbox = GtkBox::new(Orientation::Vertical, 6);
        hvbox.set_border_width(8);
        let scroll = ScrolledWindow::new(None::<&gtk::Adjustment>, None::<&gtk::Adjustment>);
        let list = ListBox::new();
        if let Ok(data) = fs::read_to_string(history_path()) {
            for line in data.lines().rev().take(100) {
                let lbl = Label::new(Some(line));
                lbl.set_xalign(0.0);
                list.add(&lbl);
            }
        }
        let nb2 = nb.clone();
        let hw2 = hwin.clone();
        list.connect_row_activated(move |_, row| {
            if let Some(child) = row.child() {
                if let Ok(lbl) = child.downcast::<Label>() {
                    let u = lbl.text().to_string();
                    if let Some(wv) = current_webview(&nb2) {
                        wv.load_uri(&u);
                    }
                    hw2.close();
                }
            }
        });
        scroll.add(&list);
        let btn_clr = Button::with_label("Очистить историю");
        let list2 = list.clone();
        btn_clr.connect_clicked(move |_| {
            let _ = fs::remove_file(history_path());
            for c in list2.children() {
                list2.remove(&c);
            }
        });
        hvbox.pack_start(&scroll, true, true, 0);
        hvbox.pack_start(&btn_clr, false, false, 0);
        hwin.add(&hvbox);
        hwin.show_all();
    });

    btn_set.connect_clicked(move |_| {
        let swin = Window::new(WindowType::Toplevel);
        swin.set_title("Настройки Yanger Browser");
        swin.set_default_size(400, 260);
        let svbox = GtkBox::new(Orientation::Vertical, 10);
        svbox.set_border_width(14);
        let lbl = Label::new(Some("Поисковая система по умолчанию:"));
        lbl.set_xalign(0.0);
        svbox.pack_start(&lbl, false, false, 0);
        for (title, key) in [
            ("DuckDuckGo (по умолчанию)", "duckduckgo"),
            ("Google", "google"),
            ("Startpage (Tor-поиск)", "startpage"),
        ] {
            let b = Button::with_label(title);
            let sw2 = swin.clone();
            b.connect_clicked(move |_| {
                save_search_engine(key);
                sw2.close();
            });
            svbox.pack_start(&b, false, false, 0);
        }
        let lbl_ui = Label::new(Some("Оформление (фон и углы):"));
        lbl_ui.set_xalign(0.0);
        svbox.pack_start(&lbl_ui, false, false, 0);
        for (title, css_val) in [
            ("Тёмный обсидиан (20px)", "#0d0f14|20px|15px"),
            ("Красный неон (14px)", "#1a0d10|14px|16px"),
            ("Синий космос (24px)", "#0d1322|24px|15px"),
        ] {
            let b = Button::with_label(title);
            let sw2 = swin.clone();
            b.connect_clicked(move |_| {
                let mut p = config_path();
                p.set_file_name("theme.txt");
                let _ = fs::write(p, css_val);
                sw2.close();
            });
            svbox.pack_start(&b, false, false, 0);
        }
        swin.add(&svbox);
        swin.show_all();
    });

    win.show_all();
    gtk::main();
}
