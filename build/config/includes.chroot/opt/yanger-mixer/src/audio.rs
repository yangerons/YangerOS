//! Работа со звуком через pactl (PulseAudio и pipewire-pulse).
use serde_json::Value;
use std::{process::Command, sync::mpsc, time::Duration};

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
pub enum Target { Master, App(u32) }

pub enum Change { Volume(u32), Mute(bool) }

pub struct Stream {
    pub target: Target,
    pub name: String,
    pub volume: u32,
    pub muted: bool,
}

pub type State = Result<Vec<Stream>, String>;

fn pactl(args: &[&str]) -> Result<String, String> {
    let out = Command::new("pactl").args(args).env("LC_ALL", "C.UTF-8").output()
        .map_err(|e| format!("Не удалось запустить pactl: {e}"))?;
    if !out.status.success() {
        return Err(format!("pactl: {}", String::from_utf8_lossy(&out.stderr).trim()));
    }
    Ok(String::from_utf8_lossy(&out.stdout).into_owned())
}

fn list(what: &str) -> Result<Vec<Value>, String> {
    let text = pactl(&["--format=json", "list", what])?;
    serde_json::from_str(&text).map_err(|e| format!("Не разобрать ответ pactl: {e}"))
}

/// Средняя громкость по каналам, в процентах.
fn volume(v: &Value) -> u32 {
    let Some(channels) = v["volume"].as_object() else { return 0 };
    let values: Vec<u32> = channels.values()
        .filter_map(|c| c["value_percent"].as_str()?.trim_end_matches('%').trim().parse().ok())
        .collect();
    values.iter().sum::<u32>() / values.len().max(1) as u32
}

fn read() -> State {
    let default = pactl(&["get-default-sink"])?;
    let sinks = list("sinks")?;
    let sink = sinks.iter().find(|s| s["name"].as_str() == Some(default.trim()))
        .ok_or("Устройство вывода не найдено")?;
    let mut out = vec![Stream {
        target: Target::Master,
        name: "Общая громкость".into(),
        volume: volume(sink),
        muted: sink["mute"].as_bool().unwrap_or(false),
    }];
    for app in list("sink-inputs")? {
        let Some(index) = app["index"].as_u64() else { continue };
        let props = &app["properties"];
        let name = ["media.name", "application.name", "application.process.binary"].iter()
            .find_map(|k| props[*k].as_str()).unwrap_or("Приложение");
        out.push(Stream {
            target: Target::App(index as u32),
            name: name.into(),
            volume: volume(&app),
            muted: app["mute"].as_bool().unwrap_or(false),
        });
    }
    Ok(out)
}

fn apply(target: Target, change: &Change) -> Result<(), String> {
    let (kind, id) = match target {
        Target::Master => ("sink", "@DEFAULT_SINK@".to_string()),
        Target::App(i) => ("sink-input", i.to_string()),
    };
    let (what, value) = match change {
        Change::Volume(v) => ("volume", format!("{}%", (*v).min(150))),
        Change::Mute(m) => ("mute", u8::from(*m).to_string()),
    };
    pactl(&[&format!("set-{kind}-{what}"), &id, &value]).map(drop)
}

/// Один фоновый поток: окно не зависает, а команды идут по порядку.
pub fn worker(commands: mpsc::Receiver<(Target, Change)>, states: mpsc::Sender<State>) {
    loop {
        if states.send(read()).is_err() {
            return;
        }
        let mut pending = match commands.recv_timeout(Duration::from_secs(1)) {
            Ok(first) => vec![first],
            Err(mpsc::RecvTimeoutError::Timeout) => continue,
            Err(mpsc::RecvTimeoutError::Disconnected) => return,
        };
        pending.extend(commands.try_iter());
        // При перетаскивании ползунка важно только последнее значение.
        for (i, (target, change)) in pending.iter().enumerate() {
            let outdated = pending[i + 1..].iter()
                .any(|(t, c)| t == target && std::mem::discriminant(c) == std::mem::discriminant(change));
            if !outdated {
                if let Err(e) = apply(*target, change) {
                    eprintln!("{e}");
                }
            }
        }
    }
}
