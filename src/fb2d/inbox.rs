use crate::archive::{self, Index};
use crate::storage::{
    hash, is_uuid, json, present, publish, record, regular, sync, MAX_METADATA, MAX_SOURCE,
};
use crate::Config;
use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::Path;
use std::time::SystemTime;

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Submission {
    pub original_name: String,
    pub source: String,
    pub destination: String,
}

pub fn component(s: &str) -> bool {
    !matches!(s, "" | "." | "..")
        && s.len() <= 255
        && !s.contains(['/', '\\'])
        && !s.chars().any(char::is_control)
}

pub fn format(name: &str) -> Result<String> {
    ensure!(component(name), "invalid original name");
    let ext = Path::new(name)
        .extension()
        .and_then(|s| s.to_str())
        .context("missing file extension")?
        .to_ascii_lowercase();
    ensure!(
        matches!(ext.as_str(), "fb2" | "epub" | "pdf" | "rmdoc"),
        "unsupported format"
    );
    Ok(ext)
}

pub fn target(ext: &str) -> &str {
    if ext == "fb2" {
        "epub"
    } else {
        ext
    }
}

impl Submission {
    pub fn validate(&self) -> Result<String> {
        ensure!(
            matches!(self.source.as_str(), "web" | "local" | "demo" | "usb-drive"),
            "unknown source"
        );
        let dest = &self.destination;
        if !dest.is_empty() && !is_uuid(dest) {
            ensure!(
                dest.len() <= 4096
                    && dest.split('/').count() <= 64
                    && dest.split('/').all(component)
                    && !is_uuid(&dest.to_ascii_lowercase()),
                "invalid destination"
            );
        }
        format(&self.original_name)
    }

    pub fn load(dir: &Path) -> Result<Self> {
        let metadata: Self = json(&dir.join("metadata.json"), MAX_METADATA)?;
        metadata.validate()?;
        Ok(metadata)
    }
}

pub fn accept(config: &Config, index: &Index, path: &Path) -> Result<bool> {
    if !present(path)? {
        return Ok(false);
    }
    let kind = path.symlink_metadata()?;
    let name = path.file_name().unwrap().to_string_lossy();
    let root = &config.root;
    if kind.is_dir() {
        let id = name.as_bytes();
        if id.len() > 128
            || !id
                .iter()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_'))
        {
            reject(root, path, "invalid submission id")?;
            return Ok(false);
        }
        publish(path, &root.join("pending"))?;
    } else if kind.is_file() && name.to_ascii_lowercase().ends_with(".fb2") {
        // Preserve a legacy drop's name across the claim, including power loss
        // between moving its payload and publishing the submission directory.
        let legacy = root.join("legacy");
        fs::create_dir(&legacy)?;
        sync(root)?;
        let metadata = Submission {
            original_name: name.into_owned(),
            source: "local".into(),
            destination: String::new(),
        };
        record(&legacy, "metadata.json", &serde_json::to_string(&metadata)?)?;
        publish(path, &legacy.join("payload"))?;
    } else {
        return Ok(false);
    }
    recover(config, index)?;
    Ok(true)
}

fn reject(root: &Path, path: &Path, reason: &str) -> Result<()> {
    let id = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)?
        .as_nanos();
    let rejected = root.join("rejected").join(id.to_string());
    eprintln!("{reason}; retaining at {rejected:?}");
    publish(path, &rejected)
}

fn validate(dir: &Path) -> Result<String> {
    ensure!(dir.symlink_metadata()?.is_dir(), "invalid claim");
    ensure!(
        fs::read_dir(dir)?.count() == 2,
        "unexpected submission contents"
    );
    Submission::load(dir)?;
    regular(&dir.join("metadata.json"), MAX_METADATA)?.sync_all()?;
    let input = dir.join("payload");
    regular(&input, MAX_SOURCE)?.sync_all()?;
    sync(dir)?;
    hash(&input, MAX_SOURCE)
}

pub fn recover(config: &Config, index: &Index) -> Result<()> {
    let root = &config.root;
    let pending = root.join("pending");
    let legacy = root.join("legacy");
    if present(&legacy)? {
        ensure!(legacy.symlink_metadata()?.is_dir(), "invalid legacy claim");
        if present(&legacy.join("payload"))? {
            publish(&legacy, &pending)?;
        } else {
            // Rename never happened: the producer's file is still in inbox.
            fs::remove_dir_all(&legacy)?;
            sync(root)?;
        }
    }
    if present(&pending)? {
        match validate(&pending) {
            Ok(digest) => claim(config, index, &pending, &digest, false)?,
            Err(err) => reject(root, &pending, &format!("invalid submission: {err:#}"))?,
        }
    }
    let old = root.join("pending.fb2");
    if present(&old)? {
        let digest = match hash(&old, MAX_SOURCE) {
            Ok(digest) => digest,
            Err(err) => return reject(root, &old, &format!("invalid pending file: {err:#}")),
        };
        sync(&old)?;
        claim(config, index, &old, &digest, true)?;
    }
    Ok(())
}

// A modern job starts life as the entire claimed directory. The worker
// normalizes payload -> original.<ext> only after the job is durable.
fn claim(config: &Config, index: &Index, pending: &Path, digest: &str, old: bool) -> Result<()> {
    let root = &config.root;
    let jobs = root.join("jobs");
    let dir = jobs.join(digest);
    if let Some(id) = index.lookup(digest) {
        if let Err(err) = archive::verify_copy(config, id, digest) {
            return reject(
                root,
                pending,
                &format!("cannot verify archive {id}: {err:#}"),
            );
        }
    } else if present(&dir)? {
        ensure!(dir.symlink_metadata()?.is_dir(), "invalid job path");
        let ext = if present(&dir.join("metadata.json"))? {
            match Submission::load(&dir) {
                Ok(info) => info.validate()?,
                Err(err) => {
                    return reject(root, pending, &format!("invalid job {digest}: {err:#}"))
                }
            }
        } else {
            "fb2".into()
        };
        let mut input = dir.join(format!("original.{ext}"));
        if present(&dir.join("payload"))? {
            input = dir.join("payload");
        }
        if hash(&input, MAX_SOURCE).as_deref().ok() != Some(digest) {
            if old && fs::read_dir(&dir)?.next().is_none() {
                return publish(pending, &input);
            }
            return reject(root, pending, &format!("cannot verify active job {digest}"));
        }
        eprintln!("{digest}: duplicate of active job");
    } else if old {
        fs::create_dir(&dir)?;
        sync(&jobs)?;
        return publish(pending, &dir.join("original.fb2"));
    } else {
        return publish(pending, &dir);
    }
    if old {
        fs::remove_file(pending)?;
    } else {
        fs::remove_dir_all(pending)?;
    }
    sync(root)
}
