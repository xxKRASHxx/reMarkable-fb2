use anyhow::{ensure, Result};
use rustix::fs::{renameat_with, RenameFlags, CWD};
use serde::de::DeserializeOwned;
use sha2::{Digest, Sha256};
use std::fs::{self, File};
use std::io::{self, ErrorKind, Read, Write};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;

pub const MAX_SOURCE: u64 = 64 * 1024 * 1024;
pub const MAX_METADATA: u64 = 32 * 1024;

// Unlike Path::exists, never confuse a broken link with a free pathname.
pub fn present(path: &Path) -> Result<bool> {
    match path.symlink_metadata() {
        Ok(_) => Ok(true),
        Err(err) if err.kind() == ErrorKind::NotFound => Ok(false),
        Err(err) => Err(err.into()),
    }
}

pub fn sync(path: &Path) -> Result<()> {
    File::open(path)?.sync_all()?;
    Ok(())
}

pub fn publish(from: &Path, to: &Path) -> Result<()> {
    renameat_with(CWD, from, CWD, to, RenameFlags::NOREPLACE)?;
    sync(to.parent().unwrap())?;
    if from.parent() != to.parent() {
        sync(from.parent().unwrap())?;
    }
    Ok(())
}

pub fn record(dir: &Path, name: &str, text: &str) -> Result<()> {
    let mut temp = tempfile::NamedTempFile::new_in(dir)?;
    writeln!(temp, "{text}")?;
    temp.as_file().sync_all()?;
    temp.persist(dir.join(name))?;
    sync(dir)
}

pub fn remove(path: &Path) -> Result<()> {
    match fs::remove_file(path) {
        Err(err) if err.kind() == ErrorKind::NotFound => Ok(()),
        Err(err) => Err(err.into()),
        Ok(()) => sync(path.parent().unwrap()),
    }
}

pub fn regular(path: &Path, limit: u64) -> Result<File> {
    let file = File::options()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)?;
    let meta = file.metadata()?;
    ensure!(
        meta.is_file() && meta.nlink() == 1 && (1..=limit).contains(&meta.len()),
        "invalid file type, link count or size: {path:?}"
    );
    Ok(file)
}

pub fn text(path: &Path, limit: u64) -> Result<String> {
    let mut text = String::new();
    regular(path, limit)?
        .take(limit + 1)
        .read_to_string(&mut text)?;
    ensure!(text.len() as u64 <= limit, "oversized {path:?}");
    Ok(text)
}

pub fn json<T: DeserializeOwned>(path: &Path, limit: u64) -> Result<T> {
    Ok(serde_json::from_str(&text(path, limit)?)?)
}

pub fn hash(path: &Path, limit: u64) -> Result<String> {
    let input = regular(path, limit)?;
    let size = input.metadata()?.len();
    let mut digest = Sha256::new();
    ensure!(
        io::copy(&mut input.take(size + 1), &mut digest)? == size,
        "file changed while hashing: {path:?}"
    );
    Ok(format!("{:x}", digest.finalize()))
}

pub fn is_hash(name: &str) -> bool {
    name.len() == 64
        && name
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

pub fn is_uuid(value: &str) -> bool {
    value.len() == 36
        && value.bytes().enumerate().all(|(i, c)| match i {
            8 | 13 | 18 | 23 => c == b'-',
            _ => c.is_ascii_hexdigit() && !c.is_ascii_uppercase(),
        })
}
