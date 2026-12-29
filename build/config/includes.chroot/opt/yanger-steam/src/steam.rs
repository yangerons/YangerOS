use std::{collections::HashMap, env, fs, path::{Path, PathBuf}, process::{Command, Stdio}};

pub enum Vdf { Str(String), Obj(Vec<(String, Vdf)>) }

impl Vdf {
    /// Ключи в файлах Steam пишутся в разном регистре.
    pub fn get(&self, key: &str) -> Option<&Vdf> {
        self.entries().iter().find(|(k, _)| k.eq_ignore_ascii_case(key)).map(|(_, v)| v)
    }
    pub fn path(&self, keys: &[&str]) -> Option<&Vdf> {
        keys.iter().try_fold(self, |v, k| v.get(k))
    }
    pub fn entries(&self) -> &[(String, Vdf)] {
        match self { Vdf::Obj(e) => e, _ => &[] }
    }
    pub fn text(&self, key: &str) -> Option<&str> {
        match self.get(key) { Some(Vdf::Str(s)) => Some(s), _ => None }
    }
    fn num(&self, key: &str) -> u64 {
        self.text(key).and_then(|s| s.parse().ok()).unwrap_or(0)
    }
    fn load(path: &Path) -> Option<Vdf> {
        let text = String::from_utf8_lossy(&fs::read(path).ok()?).into_owned();
        Some(parse_obj(&mut text.chars().peekable()))
    }
}

type Chars<'a> = std::iter::Peekable<std::str::Chars<'a>>;

enum Token { Str(String), Open, Close }

fn token(c: &mut Chars) -> Option<Token> {
    loop {
        match c.next()? {
            '{' => return Some(Token::Open),
            '}' => return Some(Token::Close),
            '"' => {
                let mut s = String::new();
                while let Some(ch) = c.next() {
                    match ch {
                        '"' => break,
                        '\\' => s.push(match c.next()? { 'n' => '\n', 't' => '\t', x => x }),
                        x => s.push(x),
                    }
                }
                return Some(Token::Str(s));
            }
            '/' if c.peek() == Some(&'/') => { c.find(|&x| x == '\n'); }
            _ => {}
        }
    }
}

fn parse_obj(c: &mut Chars) -> Vdf {
    let mut out = Vec::new();
    while let Some(Token::Str(key)) = token(c) {
        match token(c) {
            Some(Token::Str(v)) => out.push((key, Vdf::Str(v))),
            Some(Token::Open) => out.push((key, parse_obj(c))),
            _ => break,
        }
    }
    Vdf::Obj(out)
}

pub fn command(program: &str) -> Command {
    #[allow(unused_mut)]
    let mut cmd = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    cmd
}

pub fn open_url(url: &str) {
    let opener = if cfg!(windows) { "explorer" } else { "xdg-open" };
    if let Err(e) = command(opener).arg(url).spawn() {
        eprintln!("Не удалось открыть {url}: {e}");
    }
}

fn find_root() -> Option<PathBuf> {
    let mut candidates: Vec<PathBuf> = env::var_os("STEAM_DIR").map(PathBuf::from).into_iter().collect();
    if cfg!(windows) {
        if let Ok(o) = command("reg").args(["query", r"HKCU\Software\Valve\Steam", "/v", "SteamPath"]).output() {
            if let Some((_, p)) = String::from_utf8_lossy(&o.stdout).split_once("REG_SZ") {
                candidates.push(PathBuf::from(p.trim()));
            }
        }
        candidates.push(PathBuf::from(r"C:\Program Files (x86)\Steam"));
    } else if let Some(home) = env::var_os("HOME").map(PathBuf::from) {
        candidates.push(home.join(".steam/steam"));
        candidates.push(home.join(".steam/debian-installation"));
        candidates.push(home.join(".local/share/Steam"));
    }
    candidates.into_iter().find(|p| p.join("steamapps").is_dir())
}

pub struct Game {
    pub id: u32,
    pub name: String,
    pub size: u64,
    pub minutes: u64,
    pub banner: Option<PathBuf>,
    pub cover: Option<PathBuf>,
    pub achievements: Option<(u64, u64)>,
}
pub struct Friend { pub id: u64, pub name: String }

#[derive(Default)]
pub struct Data {
    pub found: bool,
    pub root: PathBuf,
    pub games: Vec<Game>,
    pub friends: Vec<Friend>,
    pub nick: String,
    pub steam_id: u64,
    pub avatar: Option<PathBuf>,
}

const ID_BASE: u64 = 76_561_197_960_265_728;

pub fn load() -> Data {
    let mut data = Data::default();
    let Some(root) = find_root() else { return data };
    data.found = true;
    data.root = root.clone();

    // Активный пользователь: MostRecent = 1.
    if let Some(v) = Vdf::load(&root.join("config/loginusers.vdf")) {
        let users = v.get("users").map(Vdf::entries).unwrap_or_default();
        if let Some((id, u)) = users.iter().find(|(_, u)| u.num("MostRecent") == 1).or(users.first()) {
            data.steam_id = id.parse().unwrap_or(0);
            data.nick = u.text("PersonaName").unwrap_or("").into();
            data.avatar = Some(root.join(format!("config/avatarcache/{id}.png"))).filter(|p| p.is_file());
        }
    }

    let mut played: HashMap<u32, u64> = HashMap::new();
    let account = data.steam_id.saturating_sub(ID_BASE);
    let local = root.join(format!("userdata/{account}/config/localconfig.vdf"));
    if let Some(v) = Vdf::load(&local) {
        if let Some(store) = v.get("UserLocalConfigStore") {
            for (id, app) in store.path(&["Software", "Valve", "Steam", "apps"]).map(Vdf::entries).unwrap_or_default() {
                if let Ok(id) = id.parse() {
                    played.insert(id, app.num("Playtime"));
                }
            }
            for (id, f) in store.get("friends").map(Vdf::entries).unwrap_or_default() {
                let (Ok(id), Some(name)) = (id.parse::<u64>(), f.text("name")) else { continue };
                // В localconfig.vdf ключи друзей уже являются SteamID64.
                if id != data.steam_id && id >= ID_BASE {
                    data.friends.push(Friend { id, name: name.into() });
                }
            }
            data.friends.sort_by_key(|f| f.name.to_lowercase());
        }
    }

    let mut libs = vec![root.clone()];
    if let Some(v) = Vdf::load(&root.join("steamapps/libraryfolders.vdf")) {
        for (_, lib) in v.get("libraryfolders").map(Vdf::entries).unwrap_or_default() {
            if let Some(p) = lib.text("path") {
                libs.push(p.into());
            }
        }
    }
    for lib in libs {
        let Ok(dir) = fs::read_dir(lib.join("steamapps")) else { continue };
        for entry in dir.flatten() {
            let file = entry.file_name().to_string_lossy().into_owned();
            if !file.starts_with("appmanifest_") || !file.ends_with(".acf") { continue }
            let Some(v) = Vdf::load(&entry.path()) else { continue };
            let Some(app) = v.get("AppState") else { continue };
            let id = app.num("appid") as u32;
            let name = app.text("name").unwrap_or("").to_string();
            let tool = id == 228980 || name.starts_with("Proton") || name.starts_with("Steam Linux Runtime");
            if id == 0 || name.is_empty() || tool || data.games.iter().any(|g| g.id == id) { continue }
            data.games.push(Game {
                id,
                name,
                size: app.num("SizeOnDisk"),
                minutes: played.get(&id).copied().unwrap_or(0),
                banner: art(&root, id, &["library_hero.jpg", "library_header.jpg", "header.jpg"]),
                cover: art(&root, id, &["library_600x900.jpg", "library_capsule.jpg"]),
                achievements: achievements(&root, account, id),
            });
        }
    }
    data.games.sort_by_key(|g| g.name.to_lowercase());
    data
}

/// Обложка из локального кэша; расположение зависит от версии Steam.
fn art(root: &Path, id: u32, names: &[&str]) -> Option<PathBuf> {
    let cache = root.join("appcache/librarycache");
    let mut dirs = vec![cache.join(id.to_string())];
    if let Ok(sub) = fs::read_dir(&dirs[0]) {
        dirs.extend(sub.flatten().map(|e| e.path()).filter(|p| p.is_dir()));
    }
    names.iter()
        .flat_map(|n| dirs.iter().map(move |d| d.join(n)))
        .chain(names.iter().map(|n| cache.join(format!("{id}_{n}"))))
        .find(|p| p.is_file())
}

fn achievements(root: &Path, account: u64, id: u32) -> Option<(u64, u64)> {
    fn find(v: &serde_json::Value) -> Option<(u64, u64)> {
        if let (Some(a), Some(t)) = (v["nAchieved"].as_u64(), v["nTotal"].as_u64()) {
            return Some((a, t));
        }
        match v {
            serde_json::Value::Array(a) => a.iter().find_map(find),
            serde_json::Value::Object(o) => o.values().find_map(find),
            _ => None,
        }
    }
    let file = root.join(format!("userdata/{account}/config/librarycache/{id}.json"));
    find(&serde_json::from_slice(&fs::read(file).ok()?).ok()?)
}

/// Онлайн-статусы есть только в Web API (локально Steam их не хранит).
pub fn fetch_statuses(key: &str, steam_id: u64) -> Result<Vec<(String, String, bool)>, String> {
    if !key.chars().all(|c| c.is_ascii_alphanumeric()) {
        return Err("неверный формат ключа".into());
    }
    let api = "https://api.steampowered.com/ISteamUser";
    let list = get_json(&format!("{api}/GetFriendList/v1/?key={key}&steamid={steam_id}&relationship=friend"))?;
    let ids: Vec<&str> = list["friendslist"]["friends"].as_array()
        .ok_or("список друзей скрыт настройками приватности")?
        .iter().filter_map(|f| f["steamid"].as_str()).collect();
    let mut out = Vec::new();
    for chunk in ids.chunks(100) {
        let j = get_json(&format!("{api}/GetPlayerSummaries/v2/?key={key}&steamids={}", chunk.join(",")))?;
        for p in j["response"]["players"].as_array().into_iter().flatten() {
            let state = p["personastate"].as_u64().unwrap_or(0);
            let game = p["gameextrainfo"].as_str();
            let status = match (game, state) {
                (Some(g), _) => format!("Играет: {g}"),
                (_, 0) => "Не в сети".into(),
                (_, 2) => "Занят".into(),
                (_, 3 | 4) => "Отошёл".into(),
                _ => "В сети".into(),
            };
            let name = p["personaname"].as_str().unwrap_or("?").to_string();
            out.push((name, status, state > 0 || game.is_some()));
        }
    }
    out.sort_by_key(|f| (!f.2, f.0.to_lowercase()));
    Ok(out)
}

/// URL с ключом передаётся через stdin, чтобы не светиться в списке процессов.
fn get_json(url: &str) -> Result<serde_json::Value, String> {
    use std::io::Write;
    let mut child = command("curl").args(["-s", "--fail", "--max-time", "15", "-K", "-"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().map_err(|e| format!("curl: {e}"))?;
    child.stdin.take().ok_or("curl: нет stdin")?
        .write_all(format!("url = \"{url}\"\n").as_bytes()).map_err(|e| e.to_string())?;
    let out = child.wait_with_output().map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err("Steam API не ответил (ключ, сеть или приватность)".into());
    }
    serde_json::from_slice(&out.stdout).map_err(|e| e.to_string())
}
