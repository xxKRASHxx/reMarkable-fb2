use crate::{epub, worker, Config};
use anyhow::{bail, ensure, Context, Result};
use rustix::fs::{renameat_with, RenameFlags, CWD};
use std::fs::{self, File};
use std::io::{ErrorKind, Write};
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, SystemTime};

const MAX_SOURCE: u64 = 64 * 1024 * 1024;
const MAX_ATTEMPTS: u32 = 3;

fn sync(dir: &Path) -> Result<()> {
    File::open(dir)?.sync_all()?;
    Ok(())
}

fn publish(from: &Path, to: &Path) -> Result<()> {
    renameat_with(CWD, from, CWD, to, RenameFlags::NOREPLACE)?;
    sync(to.parent().unwrap())
}

fn record(dir: &Path, name: &str, text: &str) -> Result<()> {
    let temp = dir.join(".state.tmp");
    let mut file = File::create(&temp)?;
    writeln!(file, "{text}")?;
    file.sync_all()?;
    fs::rename(temp, dir.join(name))?;
    sync(dir)
}

fn remove(path: &Path) -> Result<()> {
    match fs::remove_file(path) {
        Err(err) if err.kind() == ErrorKind::NotFound => Ok(()),
        Err(err) => Err(err.into()),
        Ok(()) => sync(path.parent().unwrap()),
    }
}

fn is_hash(name: &str) -> bool {
    name.len() == 64
        && name
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

fn hash(path: &Path) -> Result<String> {
    let meta = path.symlink_metadata()?;
    ensure!(
        meta.is_file() && meta.nlink() == 1 && meta.len() <= MAX_SOURCE,
        "invalid retained source"
    );
    let output = Command::new("sha256sum")
        .stdin(File::open(path)?)
        .output()?;
    let text = std::str::from_utf8(&output.stdout)?;
    let digest = text.split_whitespace().next().unwrap_or_default();
    ensure!(
        output.status.success() && is_hash(digest),
        "sha256sum failed"
    );
    Ok(digest.to_owned())
}

pub fn accept(root: &Path, path: &Path) -> Result<bool> {
    if path.extension().is_none_or(|ext| ext != "fb2") {
        return Ok(false);
    }
    match path.symlink_metadata() {
        Ok(meta) if !meta.is_file() => return Ok(false),
        Err(err) if err.kind() == ErrorKind::NotFound => return Ok(false),
        Err(err) => return Err(err.into()),
        _ => {}
    }
    // Claim before hashing: a producer can reuse the name once it disappears.
    publish(path, &root.join("pending.fb2"))?;
    sync(&root.join("inbox"))?;
    recover(root)?;
    Ok(true)
}

fn reject(root: &Path, reason: &str) -> Result<()> {
    let id = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)?
        .as_nanos();
    let path = root.join("rejected").join(format!("{id}.fb2"));
    eprintln!("{reason}; retaining at {path:?}");
    publish(&root.join("pending.fb2"), &path)?;
    sync(root)
}

pub fn recover(root: &Path) -> Result<()> {
    let pending = root.join("pending.fb2");
    let meta = match pending.symlink_metadata() {
        Ok(meta) => meta,
        Err(err) if err.kind() == ErrorKind::NotFound => return Ok(()),
        Err(err) => return Err(err.into()),
    };
    if !meta.is_file() || meta.nlink() != 1 || meta.len() == 0 || meta.len() > MAX_SOURCE {
        return reject(root, "invalid file type, link count or size");
    }
    File::open(&pending)?.sync_all()?;
    let digest = hash(&pending)?;
    let jobs = root.join("jobs");
    let dir = jobs.join(&digest);
    fs::create_dir_all(&dir)?;
    ensure!(dir.symlink_metadata()?.is_dir(), "invalid job path");
    sync(&jobs)?;
    let original = dir.join("original.fb2");
    if original.try_exists()? {
        if hash(&original).as_deref().ok() != Some(&digest) {
            return reject(root, &format!("cannot verify retained original: {digest}"));
        }
        remove(&pending)?;
        eprintln!("{digest}: duplicate");
    } else {
        publish(&pending, &original)?;
        sync(root)?;
    }
    Ok(())
}

// The files are the state machine. A crash can discard a temporary conversion,
// never the original or a durable registration intent.
pub fn process(config: &Config) -> Result<bool> {
    let mut retry = false;
    for entry in fs::read_dir(config.root.join("jobs"))? {
        let entry = entry?;
        let dir = entry.path();
        let digest = entry.file_name();
        let Some(digest) = digest.to_str().filter(|s| is_hash(s)) else {
            continue;
        };
        if !entry.file_type()?.is_dir()
            || dir.join("imported.uuid").try_exists()?
            || dir.join("registering").try_exists()?
            || (config.registrar.is_none() && dir.join("book.epub").try_exists()?)
        {
            continue;
        }
        let error = dir.join("error.txt");
        let mut attempts = 0;
        if error.try_exists()? {
            attempts = fs::read_to_string(&error)?
                .lines()
                .next()
                .context("missing attempt count")?
                .parse()?;
            if attempts >= MAX_ATTEMPTS {
                continue;
            }
            if error.metadata()?.modified()?.elapsed().unwrap_or_default()
                < Duration::from_secs(5 * u64::from(attempts))
            {
                retry = true;
                continue;
            }
        }
        if let Err(err) = run_job(config, &dir, digest) {
            attempts += 1;
            eprintln!("{digest}: attempt {attempts}: {err:#}");
            record(&dir, "error.txt", &format!("{attempts}\n{err:#}"))?;
            retry |= attempts < MAX_ATTEMPTS && !dir.join("registering").try_exists()?;
        } else {
            remove(&error)?;
        }
    }
    Ok(retry)
}

fn convert(config: &Config, input: &Path, temp: &Path, book: &Path) -> Result<()> {
    let mut command = Command::new(&config.converter);
    command.arg(input).arg(temp).stdout(Stdio::null());
    let status = worker::wait(worker::spawn(&mut command)?, config.timeout)?;
    ensure!(status.success(), "converter: {status}");
    epub::validate(temp).context("invalid converter output")?;
    File::open(temp)?.sync_all()?;
    publish(temp, book)
}

fn run_job(config: &Config, dir: &Path, digest: &str) -> Result<()> {
    let input = dir.join("original.fb2");
    ensure!(hash(&input)? == digest, "retained original changed");
    let book = dir.join("book.epub");
    if !book.try_exists()? {
        // The converter uses its own temporary files. Discard the entire
        // scratch directory on failure or after an interrupted conversion.
        let scratch = dir.join("converting");
        if scratch.try_exists()? {
            fs::remove_dir_all(&scratch)?;
        }
        fs::create_dir(&scratch)?;
        let result = convert(config, &input, &scratch.join("output.epub"), &book);
        fs::remove_dir_all(&scratch)?;
        result?;
        eprintln!("{digest}: ready {book:?}");
    } else {
        epub::validate(&book).context("invalid queued EPUB")?;
    }
    let Some(registrar) = &config.registrar else {
        return Ok(());
    };

    // The adapter must reconcile by hash before importing. Even valid stdout is
    // not a receipt without a successful exit. Leave intent in place on ambiguity;
    // an operator must verify the UUID or prove absence before clearing intent.
    let stdout = dir.join("registrar.stdout");
    let mut command = Command::new(registrar);
    command
        .arg(&book)
        .arg(digest)
        .stdout(File::create(&stdout)?);
    let intent = dir.join("registering");
    record(dir, "registering", digest)?;
    let child = match worker::spawn(&mut command) {
        Ok(child) => child,
        Err(err) => {
            remove(&intent)?;
            return Err(err);
        }
    };
    let status = worker::wait(child, config.timeout)?;
    if status.code() == Some(75) {
        remove(&intent)?;
        bail!("registrar confirmed no import; safe to retry");
    }
    ensure!(
        status.success(),
        "registrar: {status}; reconcile before retry"
    );
    ensure!(stdout.metadata()?.len() <= 128, "oversized receipt");
    let text = fs::read_to_string(&stdout)?;
    let uuid = text.trim();
    ensure!(
        is_uuid(uuid),
        "invalid registrar UUID; reconcile before retry"
    );
    record(dir, "imported.uuid", uuid)?;
    remove(&intent)?;
    remove(&stdout)?;
    eprintln!("{digest}: imported {uuid}");
    Ok(())
}

fn is_uuid(value: &str) -> bool {
    value.len() == 36
        && value.bytes().enumerate().all(|(i, c)| match i {
            8 | 13 | 18 | 23 => c == b'-',
            _ => c.is_ascii_hexdigit(),
        })
}
