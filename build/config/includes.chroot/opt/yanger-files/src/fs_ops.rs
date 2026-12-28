use std::{fs, io, path::{Path, PathBuf}};

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, msg)
}

/// Свободное имя в папке, чтобы вставка ничего не перезаписывала.
fn free_name(dir: &Path, name: &str) -> PathBuf {
    let mut target = dir.join(name);
    let p = Path::new(name);
    let stem = p.file_stem().unwrap_or_default().to_string_lossy();
    let ext = p.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
    let mut n = 1;
    while target.symlink_metadata().is_ok() {
        target = dir.join(format!("{stem} (копия {n}){ext}"));
        n += 1;
    }
    target
}

pub fn paste(source: &Path, dir: &Path) -> io::Result<()> {
    let name = source.file_name().ok_or_else(|| invalid("нельзя копировать корень"))?;
    if source.symlink_metadata()?.is_dir() && dir.canonicalize()?.starts_with(source.canonicalize()?) {
        return Err(invalid("нельзя вставить папку внутрь самой себя"));
    }
    copy(source, &free_name(dir, &name.to_string_lossy()))
}

fn copy(from: &Path, to: &Path) -> io::Result<()> {
    let meta = from.symlink_metadata()?;
    if meta.is_dir() {
        fs::create_dir(to)?;
        for entry in fs::read_dir(from)? {
            let entry = entry?;
            copy(&entry.path(), &to.join(entry.file_name()))?;
        }
        fs::set_permissions(to, meta.permissions())
    } else if meta.is_file() {
        fs::copy(from, to).map(drop)
    } else {
        #[cfg(unix)]
        if meta.is_symlink() {
            return std::os::unix::fs::symlink(fs::read_link(from)?, to);
        }
        Err(invalid("этот тип файла не копируется"))
    }
}

pub fn child_path(dir: &Path, name: &str) -> io::Result<PathBuf> {
    if name.is_empty() || name == "." || name == ".." || name.contains(std::path::is_separator) {
        return Err(invalid("недопустимое имя"));
    }
    Ok(dir.join(name))
}

pub fn rename(path: &Path, name: &str) -> io::Result<()> {
    let target = child_path(path.parent().ok_or_else(|| invalid("нет родителя"))?, name)?;
    if target.symlink_metadata().is_ok() {
        return Err(invalid("такое имя уже занято"));
    }
    fs::rename(path, target)
}

pub fn size_text(bytes: u64) -> String {
    let mut value = bytes as f64;
    let mut unit = 0;
    while value >= 1024.0 && unit < 4 {
        value /= 1024.0;
        unit += 1;
    }
    let digits = if unit == 0 { 0 } else { 1 };
    format!("{value:.digits$} {}", ["Б", "КБ", "МБ", "ГБ", "ТБ"][unit])
}
