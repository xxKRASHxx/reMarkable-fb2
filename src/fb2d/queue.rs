use crate::archive::{self, Index};
use crate::inbox::{target, Submission};
use crate::storage::{
    hash, is_hash, is_uuid, present, publish, record, remove, sync, text, MAX_METADATA, MAX_SOURCE,
};
use crate::{epub, native, worker, Config};
use anyhow::{bail, ensure, Context, Result};
use std::fs::{self, File};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Duration;

const MAX_ATTEMPTS: u32 = 3;

enum Job {
    Archived,
    Queued,
    Waiting,
}

pub fn process(config: &Config, index: &mut Index) -> Result<bool> {
    let mut retry = false;
    let mut waiting = false;
    for entry in fs::read_dir(config.root.join("jobs"))? {
        let entry = entry?;
        let dir = entry.path();
        let digest = entry.file_name();
        let Some(digest) = digest.to_str().filter(|s| is_hash(s)) else {
            continue;
        };
        if !entry.file_type()?.is_dir() {
            continue;
        }
        let registered = present(&dir.join("imported.uuid"))? || present(&dir.join("registered"))?;
        let intent = dir.join("registering");
        if !registered && present(&intent)? {
            // A crash, timeout or lost reply cannot authorize another call.
            continue;
        }
        let error = dir.join("error.txt");
        let mut attempts = 0;
        // Archive recovery and migration don't call any worker, so they can
        // always be reconciled on restart, even after all retries are spent.
        if !registered && present(&error)? {
            // A damaged retry counter must neither reset this job's budget
            // nor prevent independent jobs from being processed.
            let count = text(&error, MAX_METADATA).and_then(|value| {
                Ok(value
                    .lines()
                    .next()
                    .context("missing attempt count")?
                    .parse()?)
            });
            attempts = match count {
                Ok(count) => count,
                Err(err) => {
                    eprintln!("{digest}: invalid retry state; reconcile before retry: {err:#}");
                    continue;
                }
            };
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
        match run_job(config, index, &dir, digest, registered, waiting) {
            Ok(Job::Archived) => archive::retire(&config.root, &dir)?,
            Ok(Job::Queued) => remove(&error)?,
            Ok(Job::Waiting) => waiting = true,
            Err(err) => {
                attempts += 1;
                eprintln!("{digest}: attempt {attempts}: {err:#}");
                record(&dir, "error.txt", &format!("{attempts}\n{err:#}"))?;
                retry |= attempts < MAX_ATTEMPTS && !registered && !present(&intent)?;
            }
        }
    }
    Ok(retry || waiting)
}

// Probe at most once per pass while unavailable. Never cache a positive
// result across registrations: Xochitl can restart between jobs.
fn ready(config: &Config, waiting: bool) -> Result<bool> {
    if waiting {
        return Ok(false);
    }
    if !config.wait_for_registrar {
        return Ok(true);
    }
    let mut probe = Command::new(config.registrar.as_ref().context("missing registrar")?);
    probe.arg("--ready").stdout(Stdio::null());
    let status = worker::wait(worker::spawn(&mut probe)?, config.timeout)?;
    if status.code() == Some(75) {
        return Ok(false);
    }
    ensure!(status.success(), "registrar readiness: {status}");
    Ok(true)
}

fn convert(config: &Config, input: &Path, book: &Path) -> Result<()> {
    let dir = input.parent().unwrap();
    let scratch = dir.join("converting");
    if present(&scratch)? {
        fs::remove_dir_all(&scratch)?;
    }
    fs::create_dir(&scratch)?;
    let temp = scratch.join("output.epub");
    let result = (|| {
        let mut command = Command::new(&config.converter);
        command.arg(input).arg(&temp).stdout(Stdio::null());
        let status = worker::wait(worker::spawn(&mut command)?, config.timeout)?;
        ensure!(status.success(), "converter: {status}");
        epub::validate(&temp).context("invalid converter output")?;
        sync(&temp)?;
        publish(&temp, book)
    })();
    fs::remove_dir_all(&scratch)?;
    result
}

fn run_job(
    config: &Config,
    index: &mut Index,
    dir: &Path,
    digest: &str,
    registered: bool,
    waiting: bool,
) -> Result<Job> {
    let submission = present(&dir.join("metadata.json"))?
        .then(|| Submission::load(dir))
        .transpose()?;
    let ext = match &submission {
        Some(info) => info.validate()?,
        None => "fb2".into(), // pre-inbox-format job
    };
    let input = dir.join(format!("original.{ext}"));
    if present(&dir.join("payload"))? {
        ensure!(submission.is_some() && !registered, "incomplete job");
        publish(&dir.join("payload"), &input)?;
    }
    // Convert new arrivals even while offline, but don't rehash and inflate
    // every queued book on each five-second poll. Recovery never needs IPC.
    let epub = dir.join("book.epub");
    let converting = !registered && ext == "fb2" && !present(&epub)?;
    if !registered && !converting && !ready(config, waiting)? {
        return Ok(Job::Waiting);
    }
    ensure!(
        hash(&input, MAX_SOURCE)? == digest,
        "retained original changed"
    );
    let mut marker = dir.join("registered");
    let legacy = present(&dir.join("imported.uuid"))?;
    if legacy {
        ensure!(!present(&marker)?, "conflicting registrar responses");
        marker = dir.join("imported.uuid");
    }
    let response = registered.then(|| text(&marker, 128)).transpose()?;
    index.check_partial(digest, response.as_deref().map(str::trim))?;
    if let Some(id) = index.lookup(digest) {
        ensure!(
            response.as_deref().map(str::trim) == Some(id),
            "receipt conflict"
        );
        ensure!(
            archive::verify_copy(config, id, digest)? == ext,
            "receipt format conflict"
        );
        sync(&config.root.join("library"))?;
        return Ok(Job::Archived);
    }
    let book = if ext == "fb2" {
        if converting {
            convert(config, &input, &epub)?;
            eprintln!("{digest}: ready {epub:?}");
            if !ready(config, waiting)? {
                return Ok(Job::Waiting);
            }
        } else {
            epub::validate(&epub).context("invalid queued EPUB")?;
        }
        epub
    } else {
        input
    };
    let destination = submission.as_ref().map_or("", |s| &s.destination);
    let name = submission
        .as_ref()
        .map_or("original.fb2", |s| &s.original_name);
    let format = target(&ext);
    let intent = dir.join("registering");
    if !registered {
        let Some(registrar) = &config.registrar else {
            return Ok(Job::Queued);
        };
        let parent = native::resolve(&config.library, destination)?;
        let stdout = dir.join("registrar.stdout");
        remove(&stdout)?;
        let mut command = Command::new(registrar);
        command
            .arg(&book)
            .arg(digest)
            .arg(destination)
            .arg(name)
            .arg(format)
            .stdout(File::create_new(&stdout)?);
        record(
            dir,
            "registering",
            &format!("{digest}\n{parent}\n{}", hash(&book, worker::MAX_OUTPUT)?),
        )?;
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
        let response = text(&stdout, 128)?;
        let id = response.trim();
        ensure!(
            is_uuid(id),
            "invalid registrar UUID; reconcile before retry"
        );
        // Only a successful exit promotes stdout to a durable response.
        // This is not a receipt; every recovery must still verify Xochitl.
        sync(&stdout)?;
        publish(&stdout, &marker)?;
    }
    let response = text(&marker, 128)?;
    let id = response.trim();
    ensure!(is_uuid(id), "invalid registration UUID");
    // Only a legacy or independently reconciled UUID can lack a saved
    // intent. Never infer a new destination for a damaged modern response.
    let parent = if !legacy || present(&intent)? {
        let saved = text(&intent, 256).context("missing or invalid registration intent")?;
        let fields: Vec<_> = saved.lines().collect();
        match fields.as_slice() {
            [source, parent, payload] => {
                ensure!(
                    *source == digest && *payload == hash(&book, worker::MAX_OUTPUT)?,
                    "registration intent mismatch"
                );
                let resolved = native::resolve(&config.library, destination)?;
                ensure!(
                    *parent == native::MISSING || resolved == *parent,
                    "destination changed"
                );
                Some(resolved)
            }
            [source] if legacy && *source == digest && submission.is_none() => None,
            _ => bail!("invalid registration intent"),
        }
    } else if submission.is_some() {
        Some(native::resolve(&config.library, destination)?)
    } else {
        None
    };
    native::verify(&config.library, id, &book, format, parent.as_deref())?;
    index.commit(config, dir, id, digest, submission.as_ref())?;
    eprintln!("{digest}: imported {id}");
    Ok(Job::Archived)
}
