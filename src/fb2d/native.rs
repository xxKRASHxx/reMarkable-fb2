//! Xochitl is read-only here. The configured registrar is the only writer.
use crate::storage::{hash, is_uuid, json};
use crate::worker::MAX_OUTPUT;
use anyhow::{ensure, Result};
use serde::Deserialize;
use std::collections::HashSet;
use std::fs;
use std::path::Path;

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Metadata {
    #[serde(rename = "type")]
    kind: String,
    parent: String,
    #[serde(default)]
    visible_name: String,
    #[serde(default)]
    deleted: bool,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Content {
    file_type: String,
}

fn metadata(library: &Path, uuid: &str) -> Result<Metadata> {
    ensure!(is_uuid(uuid), "invalid native UUID");
    json(&library.join(format!("{uuid}.metadata")), 1024 * 1024)
}

fn uuids(library: &Path, ext: &str) -> Result<Vec<String>> {
    let mut ids = Vec::new();
    for entry in fs::read_dir(library)? {
        let path = entry?.path();
        if path.extension().is_some_and(|e| e == ext) {
            if let Some(id) = path
                .file_stem()
                .and_then(|s| s.to_str())
                .filter(|s| is_uuid(s))
            {
                ids.push(id.to_owned());
            }
        }
    }
    Ok(ids)
}

// Pin existing folders before registering. Only a path can ask the adapter
// to create missing folders; the full path must resolve after registration.
pub const MISSING: &str = "missing";

pub fn resolve(library: &Path, destination: &str) -> Result<String> {
    if destination.is_empty() {
        return Ok(String::new());
    }
    if is_uuid(destination) {
        let mut id = destination.to_owned();
        let mut seen = HashSet::new();
        while !id.is_empty() {
            ensure!(seen.insert(id.clone()), "cyclic native path");
            let folder = metadata(library, &id)?;
            ensure!(
                folder.kind == "CollectionType" && !folder.deleted,
                "inactive folder"
            );
            id = folder.parent;
        }
        return Ok(destination.to_owned());
    }
    let mut folders = Vec::new();
    for id in uuids(library, "metadata")? {
        let folder = metadata(library, &id)?;
        folders.push((id, folder));
    }
    let mut parent = String::new();
    for name in destination.split('/') {
        let mut children = folders
            .iter()
            .filter(|(_, f)| f.parent == parent && f.visible_name == name);
        let Some((id, folder)) = children.next() else {
            return Ok(MISSING.into());
        };
        ensure!(
            children.next().is_none() && folder.kind == "CollectionType" && !folder.deleted,
            "ambiguous or inactive destination folder"
        );
        parent = id.clone();
    }
    Ok(parent)
}

pub fn verify(
    library: &Path,
    uuid: &str,
    book: &Path,
    format: &str,
    parent: Option<&str>,
) -> Result<()> {
    let digest = hash(book, MAX_OUTPUT)?;
    let size = book.symlink_metadata()?.len();
    let mut matches = Vec::new();
    for id in uuids(library, format)? {
        let path = library.join(format!("{id}.{format}"));
        if path.symlink_metadata()?.len() == size && hash(&path, MAX_OUTPUT)? == digest {
            matches.push(id);
        }
    }
    ensure!(
        matches == [uuid],
        "missing, different or ambiguous native payload"
    );
    let content: Content = json(&library.join(format!("{uuid}.content")), 16 * 1024 * 1024)?;
    let doc = metadata(library, uuid)?;
    ensure!(
        doc.kind == "DocumentType" && content.file_type == format,
        "wrong native type"
    );
    if let Some(parent) = parent {
        ensure!(
            parent != MISSING && !doc.deleted && doc.parent == parent,
            "wrong native parent or deleted document"
        );
    } else {
        // Legacy receipts have no record of the selected destination.
        ensure!(
            matches!(doc.parent.as_str(), "" | "trash") || is_uuid(&doc.parent),
            "invalid legacy parent"
        );
    }
    Ok(())
}

pub fn location(library: &Path, uuid: &str) -> Result<String> {
    let mut doc = metadata(library, uuid)?;
    let mut parts = vec![doc.visible_name];
    let mut seen = HashSet::new();
    while !doc.parent.is_empty() && doc.parent != "trash" && !doc.deleted {
        ensure!(seen.insert(doc.parent.clone()), "cyclic native path");
        doc = metadata(library, &doc.parent)?;
        parts.push(doc.visible_name);
    }
    parts.reverse();
    let root = if doc.parent == "trash" || doc.deleted {
        "Trash"
    } else {
        "My files"
    };
    Ok(format!("{root}/{}", parts.join("/")))
}
