use crate::inbox::{self, Submission};
use crate::storage::{
    hash, is_hash, is_uuid, json, present, publish, regular, remove, sync, MAX_METADATA, MAX_SOURCE,
};
use crate::{native, Config};
use anyhow::{ensure, Context, Result};
use chrono::{DateTime, SecondsFormat, Utc};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::fs;
use std::io;
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};
use std::time::SystemTime;

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Receipt {
    #[serde(deserialize_with = "Option::deserialize")]
    original_name: Option<String>,
    original_format: String,
    target_format: String,
    #[serde(deserialize_with = "Option::deserialize")]
    source: Option<String>,
    sha256: String,
    #[serde(deserialize_with = "Option::deserialize")]
    imported_at: Option<String>,
}

fn read(dir: &Path, id: &str) -> Result<Receipt> {
    ensure!(is_uuid(id), "invalid archive UUID");
    let receipt: Receipt = json(&dir.join(format!("{id}.metadata")), MAX_METADATA)?;
    ensure!(is_hash(&receipt.sha256), "invalid receipt hash");
    let ext = &receipt.original_format;
    ensure!(
        inbox::format(&format!("original.{ext}"))? == *ext
            && inbox::target(ext) == receipt.target_format,
        "invalid receipt formats"
    );
    if let Some(name) = &receipt.original_name {
        ensure!(inbox::format(name)? == *ext, "wrong original format");
    }
    if let Some(time) = &receipt.imported_at {
        ensure!(
            DateTime::parse_from_rfc3339(time)?
                .offset()
                .local_minus_utc()
                == 0,
            "non-UTC import time"
        );
    }
    ensure!(
        matches!(
            receipt.source.as_deref(),
            None | Some("demo" | "web" | "local" | "usb-drive")
        ),
        "invalid receipt source"
    );
    Ok(receipt)
}

pub struct Index {
    receipts: HashMap<String, String>,
    incomplete: HashMap<String, String>,
}

impl Index {
    pub fn load(root: &Path) -> Result<Self> {
        let dir = root.join("library");
        let mut entries = HashMap::new();
        let mut incomplete = HashMap::new();
        for entry in fs::read_dir(&dir)? {
            let path = entry?.path();
            if path.extension().is_some_and(|s| s == "fb2")
                && !present(&path.with_extension("metadata"))?
            {
                let id = path
                    .file_stem()
                    .and_then(|s| s.to_str())
                    .filter(|s| is_uuid(s))
                    .context("invalid original name")?;
                ensure!(
                    incomplete
                        .insert(hash(&path, MAX_SOURCE)?, id.to_owned())
                        .is_none(),
                    "conflicting incomplete originals"
                );
            }
            if path.extension().is_some_and(|s| s == "metadata") {
                let id = path
                    .file_stem()
                    .and_then(|s| s.to_str())
                    .context("invalid receipt name")?;
                // An unknowable identity cannot safely be treated as a new book.
                let receipt = read(&dir, id).with_context(|| format!("reconcile {path:?}"))?;
                ensure!(
                    entries.insert(receipt.sha256, id.into()).is_none(),
                    "conflicting receipts"
                );
            }
        }
        Ok(Self {
            receipts: entries,
            incomplete,
        })
    }

    pub fn lookup(&self, digest: &str) -> Option<&str> {
        self.receipts.get(digest).map(String::as_str)
    }

    pub fn check_partial(&self, digest: &str, response: Option<&str>) -> Result<()> {
        if let Some(id) = self.incomplete.get(digest) {
            ensure!(
                response == Some(id.as_str()),
                "incomplete archive for {id}; reconcile before registration"
            );
        }
        Ok(())
    }

    pub fn commit(
        &mut self,
        config: &Config,
        job: &Path,
        id: &str,
        digest: &str,
        submission: Option<&Submission>,
    ) -> Result<()> {
        let dir = config.root.join("library");
        let ext = match submission {
            Some(info) => info.validate()?,
            None => "fb2".into(),
        };
        let receipt = Receipt {
            original_name: submission.map(|s| s.original_name.clone()),
            original_format: ext.clone(),
            target_format: inbox::target(&ext).into(),
            source: submission.map(|s| s.source.clone()),
            sha256: digest.into(),
            imported_at: submission.map(|_| {
                DateTime::<Utc>::from(SystemTime::now()).to_rfc3339_opts(SecondsFormat::Secs, true)
            }),
        };
        let marker = dir.join(format!("{id}.metadata"));
        ensure!(
            !present(&marker)? && self.lookup(digest).is_none(),
            "receipt conflict"
        );
        if ext == "fb2" {
            let original = dir.join(format!("{id}.fb2"));
            if !present(&original)? {
                let mut temp = tempfile::NamedTempFile::new_in(job)?;
                let mut input = regular(&job.join("original.fb2"), MAX_SOURCE)?;
                io::copy(&mut input, &mut temp)?;
                temp.as_file().sync_all()?;
                ensure!(
                    hash(temp.path(), MAX_SOURCE)? == digest,
                    "original changed during archive"
                );
                publish(temp.path(), &original)?;
            } else {
                ensure!(
                    hash(&original, MAX_SOURCE)? == digest,
                    "archive original conflict"
                );
            }
            let link = dir.join(format!("{id}.epub"));
            if !present(&link)? {
                symlink(link_target(config, id), &link)?;
            }
            verify_link(config, id)?;
            sync(&dir)?;
        } else {
            ensure!(
                !present(&dir.join(format!("{id}.fb2")))?
                    && !present(&dir.join(format!("{id}.epub")))?,
                "archive conflict"
            );
        }
        // The job, including its durable adapter response, survives every
        // interrupted step until this last rename and directory sync.
        let mut temp = tempfile::NamedTempFile::new_in(job)?;
        serde_json::to_writer(&mut temp, &receipt)?;
        temp.as_file().sync_all()?;
        publish(temp.path(), &marker)?;
        self.receipts.insert(digest.into(), id.into());
        self.incomplete.remove(digest);
        Ok(())
    }
}

// A receipt prevents replay, but discarding a second copy also requires
// intact source bytes. For pass-through books only Xochitl has those bytes.
pub fn verify_copy(config: &Config, id: &str, digest: &str) -> Result<String> {
    let dir = config.root.join("library");
    let receipt = read(&dir, id)?;
    ensure!(receipt.sha256 == digest, "archive receipt changed");
    let ext = receipt.original_format;
    let original = if ext == "fb2" {
        dir.join(format!("{id}.fb2"))
    } else {
        config.library.join(format!("{id}.{ext}"))
    };
    ensure!(
        hash(&original, MAX_SOURCE)? == digest,
        "original changed: {original:?}"
    );
    let location =
        native::location(&config.library, id).unwrap_or_else(|_| "location unknown".into());
    eprintln!("{digest}: duplicate of {id} at {location:?}");
    Ok(ext)
}

fn link_target(config: &Config, id: &str) -> PathBuf {
    let library = if config.library == config.root.parent().unwrap().join("remarkable/xochitl") {
        PathBuf::from("../../remarkable/xochitl")
    } else {
        config.library.clone()
    };
    library.join(format!("{id}.epub"))
}

fn verify_link(config: &Config, id: &str) -> Result<()> {
    let link = config.root.join(format!("library/{id}.epub"));
    ensure!(
        fs::read_link(&link)? == link_target(config, id),
        "archive link conflict"
    );
    ensure!(link.is_file(), "native EPUB unavailable");
    Ok(())
}

// Retire the directory atomically. A crash during recursive removal must not
// put a half-empty job back in the queue, even if its intent is gone.
pub fn retire(root: &Path, job: &Path) -> Result<()> {
    publish(job, &root.join("finished"))?;
    finish(root)
}

pub fn finish(root: &Path) -> Result<()> {
    let retired = root.join("finished");
    if present(&retired)? {
        ensure!(retired.symlink_metadata()?.is_dir(), "invalid retired job");
        fs::remove_dir_all(retired)?;
        sync(root)?;
    }
    Ok(())
}

// Explicit operator attestation only; a missing listing, a stale link, or an
// unmounted library is *never* itself a deletion notification.
pub fn confirm_deleted(config: &Config, id: &str, digest: &str) -> Result<()> {
    ensure!(
        is_uuid(id) && is_hash(digest),
        "expected lowercase UUID and source SHA-256"
    );
    let dir = config.root.join("library");
    let receipt = read(&dir, id)?;
    ensure!(
        receipt.sha256 == digest,
        "confirmation does not match receipt"
    );
    ensure!(
        !present(&config.root.join("jobs").join(digest))?,
        "unresolved job"
    );
    let original = dir.join(format!("{id}.fb2"));
    let link = dir.join(format!("{id}.epub"));
    if present(&original)? {
        ensure!(
            receipt.original_format == "fb2" && hash(&original, MAX_SOURCE)? == digest,
            "conflicting original"
        );
    }
    if present(&link)? {
        // A different --library can look empty while the book is still live.
        // Compare the stored destination without following the symlink.
        ensure!(
            receipt.original_format == "fb2" && fs::read_link(&link)? == link_target(config, id),
            "archive link does not match the native library"
        );
    }
    let marker = format!("{id}.tombstone");
    for entry in fs::read_dir(&config.library)? {
        let entry = entry?;
        let name = entry.file_name();
        if name.as_encoded_bytes() == marker.as_bytes() && entry.file_type()?.is_file() {
            // Xochitl may retain this marker after permanent deletion. It
            // is neither proof of deletion nor ours to remove.
            regular(&entry.path(), MAX_METADATA).context("invalid native tombstone")?;
        } else {
            ensure!(
                !name.as_encoded_bytes().starts_with(id.as_bytes()),
                "native document still present: {name:?}"
            );
        }
    }
    let state = config.root.join("registration");
    if present(&state)? {
        ensure!(
            state.symlink_metadata()?.is_dir(),
            "invalid registration directory"
        );
        let path = state.join(digest);
        if present(&path)? {
            ensure!(
                path.symlink_metadata()?.is_dir(),
                "invalid registration state"
            );
            fs::remove_dir_all(path)?;
            sync(&state)?;
        }
    }
    if receipt.original_format == "fb2" {
        remove(&link)?;
        remove(&original)?;
    }
    // Keep identity until the very end so the same explicit confirmation
    // can complete an interrupted cleanup without authorizing a new import.
    remove(&dir.join(format!("{id}.metadata")))
}
