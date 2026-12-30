use gtk::{cairo, glib, prelude::*};
use std::{cell::RefCell, collections::HashMap, fs, process::Command, rc::Rc, time::{Duration, Instant}};

const BG: (f64, f64, f64) = (0.051, 0.059, 0.078);
const RED: (f64, f64, f64) = (0.937, 0.267, 0.267);

#[derive(Clone)]
struct ProcessSample {
    pid: u32,
    name: String,
    cpu: f64,
    rss: u64,
}

#[derive(Clone, Default)]
struct GroupedProcess {
    name: String,
    pids: Vec<u32>,
    cpu: f64,
    rss: u64,
}

struct Monitor {
    previous: HashMap<u32, (u64, Instant)>,
    previous_cpu: Option<(u64, u64)>,
    cores: f64,
    cpu_history: Vec<f64>,
    ram_history: Vec<f64>,
}

impl Monitor {
    fn new() -> Monitor {
        let cores = fs::read_to_string("/proc/cpuinfo").map(|text| {
            text.lines().filter(|line| line.starts_with("processor")).count().max(1) as f64
        }).unwrap_or(1.0);
        Monitor { previous: HashMap::new(), previous_cpu: None, cores, cpu_history: vec![0.0; 60], ram_history: vec![0.0; 60] }
    }

    fn scan(&mut self) -> Vec<ProcessSample> {
        let now = Instant::now();
        let mut seen = HashMap::new();
        let mut rows = Vec::new();
        let Ok(entries) = fs::read_dir("/proc") else { return rows };
        for entry in entries.flatten() {
            let Ok(pid) = entry.file_name().to_string_lossy().parse::<u32>() else { continue };
            let dir = entry.path();
            let Ok(stat) = fs::read_to_string(dir.join("stat")) else { continue };
            let Some(close) = stat.rfind(") ") else { continue };
            let name = stat.get(stat.find('(').unwrap_or(0) + 1..close).unwrap_or("?").to_string();
            let fields: Vec<&str> = stat[close + 2..].split_whitespace().collect();
            if fields.len() < 13 { continue }
            let Ok(utime) = fields[11].parse::<u64>() else { continue };
            let Ok(stime) = fields[12].parse::<u64>() else { continue };
            let ticks = utime.saturating_add(stime);
            let cpu = self.previous.get(&pid).map(|(old, instant)| {
                let elapsed = now.duration_since(*instant).as_secs_f64().max(0.05);
                ((ticks.saturating_sub(*old) as f64 / 100.0) / elapsed / self.cores * 100.0).clamp(0.0, 100.0)
            }).unwrap_or(0.0);
            let rss = fs::read_to_string(dir.join("statm")).ok()
                .and_then(|text| text.split_whitespace().nth(1).and_then(|v| v.parse::<u64>().ok()))
                .unwrap_or(0).saturating_mul(4096);
            seen.insert(pid, (ticks, now));
            rows.push(ProcessSample { pid, name, cpu, rss });
        }
        self.previous = seen;
        rows
    }

    fn system_memory() -> (u64, u64) {
        let mut total = 0;
        let mut available = 0;
        if let Ok(text) = fs::read_to_string("/proc/meminfo") {
            for line in text.lines() {
                let mut parts = line.split_whitespace();
                let key = parts.next().unwrap_or("");
                let value = parts.next().and_then(|v| v.parse::<u64>().ok()).unwrap_or(0).saturating_mul(1024);
                if key == "MemTotal:" { total = value; }
                if key == "MemAvailable:" { available = value; }
            }
        }
        (total, available)
    }

    fn system_cpu(&mut self) -> f64 {
        let Some(line) = fs::read_to_string("/proc/stat").ok().and_then(|text| text.lines().next().map(str::to_owned)) else { return 0.0 };
        let values: Vec<u64> = line.split_whitespace().skip(1).filter_map(|v| v.parse().ok()).collect();
        if values.len() < 4 { return 0.0 }
        let total: u64 = values.iter().sum();
        let idle = values[3].saturating_add(*values.get(4).unwrap_or(&0));
        let result = self.previous_cpu.map(|(old_total, old_idle)| {
            let total_delta = total.saturating_sub(old_total);
            if total_delta == 0 { 0.0 } else { (total_delta.saturating_sub(idle.saturating_sub(old_idle)) as f64 / total_delta as f64 * 100.0).clamp(0.0, 100.0) }
        }).unwrap_or(0.0);
        self.previous_cpu = Some((total, idle));
        result
    }
}

fn bytes(value: u64) -> String {
    let (number, unit) = if value >= 1024 * 1024 * 1024 { (value as f64 / 1024f64.powi(3), "ГБ") }
        else if value >= 1024 * 1024 { (value as f64 / 1024f64.powi(2), "МБ") }
        else { (value as f64 / 1024.0, "КБ") };
    format!("{number:.1} {unit}")
}

fn draw_graph(area: &gtk::DrawingArea, cr: &cairo::Context, values: &[f64], title: &str, color: (f64, f64, f64)) -> glib::Propagation {
    let allocation = area.allocation();
    let width = f64::from(allocation.width().max(1));
    let height = f64::from(allocation.height().max(1));
    cr.set_source_rgb(BG.0, BG.1, BG.2);
    let _ = cr.paint();
    cr.set_source_rgb(0.15, 0.17, 0.22);
    cr.set_line_width(1.0);
    for i in 1..4 { let y = height * i as f64 / 4.0; cr.move_to(0.0, y); cr.line_to(width, y); }
    let _ = cr.stroke();
    cr.set_source_rgb(color.0, color.1, color.2);
    cr.set_line_width(2.0);
    let max = 100.0;
    for (index, value) in values.iter().enumerate() {
        let x = if values.len() > 1 { width * index as f64 / (values.len() - 1) as f64 } else { 0.0 };
        let y = height - (value.clamp(0.0, max) / max * height);
        if index == 0 { cr.move_to(x, y); } else { cr.line_to(x, y); }
    }
    let _ = cr.stroke();
    cr.set_source_rgb(0.9, 0.92, 0.95);
    cr.select_font_face("Noto Sans", cairo::FontSlant::Normal, cairo::FontWeight::Bold);
    cr.set_font_size(12.0);
    cr.move_to(10.0, 18.0);
    let _ = cr.show_text(title);
    glib::Propagation::Proceed
}

fn add_column(tree: &gtk::TreeView, title: &str, index: i32, width: i32) {
    let column = gtk::TreeViewColumn::new();
    column.set_title(title);
    column.set_fixed_width(width);
    let renderer = gtk::CellRendererText::new();
    gtk::prelude::CellLayoutExt::pack_start(&column, &renderer, true);
    gtk::prelude::CellLayoutExt::add_attribute(&column, &renderer, "text", index);
    tree.append_column(&column);
}

fn main() {
    if let Err(error) = gtk::init() { eprintln!("GTK: {error}"); return; }
    let provider = gtk::CssProvider::new();
    let _ = provider.load_from_data(include_bytes!("style.css"));
    if let Some(screen) = gtk::gdk::Screen::default() { gtk::StyleContext::add_provider_for_screen(&screen, &provider, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION); }
    if let Some(settings) = gtk::Settings::default() { settings.set_gtk_application_prefer_dark_theme(true); }

    let window = gtk::Window::new(gtk::WindowType::Toplevel);
    window.set_title("Диспетчер задач YangerOS");
    window.set_default_size(980, 640);
    window.connect_delete_event(|_, _| { gtk::main_quit(); gtk::glib::Propagation::Proceed });
    let root = gtk::Box::new(gtk::Orientation::Vertical, 0);
    let top = gtk::Box::new(gtk::Orientation::Horizontal, 10);
    top.style_context().add_class("topbar");
    top.set_border_width(14);
    let title = gtk::Label::new(Some("Диспетчер задач"));
    title.style_context().add_class("title");
    top.pack_start(&title, false, false, 0);
    let status = gtk::Label::new(Some("Сканирование процессов…"));
    status.style_context().add_class("muted");
    top.pack_start(&status, true, true, 0);
    let refresh = gtk::Button::with_label("Обновить");
    top.pack_end(&refresh, false, false, 0);
    root.pack_start(&top, false, false, 0);

    let body = gtk::Box::new(gtk::Orientation::Vertical, 10);
    body.set_border_width(14);
    let graph_row = gtk::Box::new(gtk::Orientation::Horizontal, 10);
    let cpu_graph = gtk::DrawingArea::new(); cpu_graph.set_size_request(-1, 105); cpu_graph.set_hexpand(true);
    let ram_graph = gtk::DrawingArea::new(); ram_graph.set_size_request(-1, 105); ram_graph.set_hexpand(true);
    graph_row.pack_start(&cpu_graph, true, true, 0); graph_row.pack_start(&ram_graph, true, true, 0);
    body.pack_start(&graph_row, false, false, 0);

    let search = gtk::SearchEntry::new(); search.set_placeholder_text(Some("Поиск группы процессов")); body.pack_start(&search, false, false, 0);
    let store = gtk::ListStore::new(&[glib::Type::STRING, glib::Type::STRING, glib::Type::STRING, glib::Type::STRING, glib::Type::STRING]);
    let tree = gtk::TreeView::with_model(&store); tree.set_headers_visible(true); tree.set_vexpand(true); tree.set_search_column(0);
    add_column(&tree, "Группа процессов", 0, 330); add_column(&tree, "Экземпляры", 1, 100); add_column(&tree, "ЦП, %", 2, 100); add_column(&tree, "Память", 3, 130);
    let scroll = gtk::ScrolledWindow::new(gtk::Adjustment::NONE, gtk::Adjustment::NONE); scroll.add(&tree); body.pack_start(&scroll, true, true, 0);
    let bottom = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    let end = gtk::Button::with_label("Завершить задачу"); end.style_context().add_class("danger"); end.set_sensitive(false); bottom.pack_end(&end, false, false, 0);
    body.pack_start(&bottom, false, false, 0); root.pack_start(&body, true, true, 0); window.add(&root);

    let monitor = Rc::new(RefCell::new(Monitor::new()));
    let selected = Rc::new(RefCell::new(None::<String>));
    let render: Rc<dyn Fn(Vec<ProcessSample>)> = { let store = store.clone(); let search = search.clone(); let selected = selected.clone(); let tree = tree.clone(); Rc::new(move |rows: Vec<ProcessSample>| {
        let mut groups: HashMap<String, GroupedProcess> = HashMap::new();
        for row in rows { let group = groups.entry(row.name.clone()).or_insert_with(|| GroupedProcess { name: row.name, ..Default::default() }); group.pids.push(row.pid); group.cpu += row.cpu; group.rss += row.rss; }
        let query = search.text().to_string().to_lowercase(); let mut values: Vec<_> = groups.into_values().filter(|g| g.name.to_lowercase().contains(&query)).collect();
        values.sort_by(|a,b| b.cpu.partial_cmp(&a.cpu).unwrap_or(std::cmp::Ordering::Equal)); let selected_name = selected.borrow().clone(); store.clear();
        for group in values { let pid_text = group.pids.iter().map(u32::to_string).collect::<Vec<_>>().join(","); let count_text = group.pids.len().to_string(); let cpu_text = format!("{:.1}",group.cpu.min(100.0)); let memory_text = bytes(group.rss); let iter = store.append(); store.set(&iter, &[(0,&group.name),(1,&count_text),(2,&cpu_text),(3,&memory_text),(4,&pid_text)]); if selected_name.as_deref() == Some(group.name.as_str()) { tree.selection().select_iter(&iter); } }
    })};
    let graph_monitor = monitor.clone(); let graph_monitor_ram = monitor.clone();
    cpu_graph.connect_draw(move |area, cr| { let monitor = graph_monitor.borrow(); draw_graph(area, cr, &monitor.cpu_history, "ЦП", RED) });
    ram_graph.connect_draw(move |area, cr| { let monitor = graph_monitor_ram.borrow(); draw_graph(area, cr, &monitor.ram_history, "ОЗУ", (0.35, 0.75, 0.95)) });
    let monitor_tick = monitor.clone(); let render_tick = render.clone(); let status_tick = status.clone(); let cpu_tick = cpu_graph.clone(); let ram_tick = ram_graph.clone();
    let update = move || { let mut mon = monitor_tick.borrow_mut(); let rows = mon.scan(); let (total, available) = Monitor::system_memory(); let ram = if total > 0 { (total.saturating_sub(available)) as f64 / total as f64 * 100.0 } else { 0.0 }; let cpu = mon.system_cpu(); mon.cpu_history.push(cpu); if mon.cpu_history.len()>60 {mon.cpu_history.remove(0);} mon.ram_history.push(ram); if mon.ram_history.len()>60 {mon.ram_history.remove(0);} status_tick.set_text(&format!("{} процессов · ЦП {:.0}% · ОЗУ {:.0}% ({})", rows.len(), cpu, ram, bytes(total.saturating_sub(available)))); drop(mon); render_tick(rows); cpu_tick.queue_draw(); ram_tick.queue_draw(); glib::ControlFlow::Continue };
    glib::timeout_add_local(Duration::from_secs(1), update);
    let search_render = render.clone(); let monitor_search = monitor.clone(); search.connect_search_changed(move |_| { let rows = monitor_search.borrow_mut().scan(); search_render(rows); });
    let end_selected = selected.clone(); let tree_for_end = tree.clone(); end.connect_clicked(move |_| { if end_selected.borrow().is_some() { if let Some(model) = tree_for_end.model() { if let Some((_, iter)) = tree_for_end.selection().selected() { if let Ok(pids) = model.value(&iter,4).get::<String>() { for pid in pids.split(',').filter_map(|v| v.parse::<u32>().ok()) { let _ = Command::new("kill").args(["-TERM", &pid.to_string()]).status(); } } } } } });
    let selected_for_tree = selected.clone(); let end_for_tree = end.clone(); tree.selection().connect_changed(move |selection| { if let Some((model,iter))=selection.selected(){ if let Ok(name)=model.value(&iter,0).get::<String>(){*selected_for_tree.borrow_mut()=Some(name);end_for_tree.set_sensitive(true);} } else {*selected_for_tree.borrow_mut()=None;end_for_tree.set_sensitive(false);} });
    let monitor_refresh=monitor.clone(); let render_refresh=render.clone(); refresh.connect_clicked(move |_| { let rows=monitor_refresh.borrow_mut().scan(); render_refresh(rows); });
    window.show_all(); gtk::main();
}
