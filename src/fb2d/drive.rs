//! One read-only scan of an already mounted drive. No mount, network or
//! firmware operations. Every descent starts at an open directory descriptor.
use crate::inbox::{self, Submission};
use crate::storage::{is_uuid, publish, record, regular, sync, MAX_SOURCE};
use anyhow::{ensure, Context, Result};
use std::fs::{self, File};
use std::io::{self, Read};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

fn directory(path: &Path) -> Result<File> {
    Ok(File::options()
        .read(true)
        .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
        .open(path)?)
}

fn pinned(dir: &File) -> PathBuf {
    PathBuf::from(format!("/proc/self/fd/{}", dir.as_raw_fd()))
}

pub fn scan(root: &Path, mount: &Path) -> Result<()> {
    let drive = directory(mount)?;
    let import = directory(&pinned(&drive).join("Import")).context("open drive Import/")?;
    visit(root, &import, "", 0)
}

fn visit(root: &Path, dir: &File, destination: &str, depth: usize) -> Result<()> {
    ensure!(
        depth <= 64 && destination.len() <= 4096,
        "drive path too deep"
    );
    let mut entries = fs::read_dir(pinned(dir))?.collect::<io::Result<Vec<_>>>()?;
    entries.sort_by_key(|e| e.file_name());
    for entry in entries {
        let Ok(name) = entry.file_name().into_string() else {
            continue;
        };
        if name.starts_with('.') || !inbox::component(&name) {
            continue;
        }
        let kind = entry.file_type()?;
        if kind.is_dir() {
            let folder = directory(&entry.path())?;
            let path = if destination.is_empty() {
                // A UUID is a pointer, never infer one from a drive folder.
                ensure!(
                    !is_uuid(&name.to_ascii_lowercase()),
                    "ambiguous drive folder"
                );
                name
            } else {
                format!("{destination}/{name}")
            };
            visit(root, &folder, &path, depth + 1)?;
        } else if kind.is_file() && inbox::format(&name).is_ok() {
            let metadata = Submission {
                original_name: name,
                source: "usb-drive".into(),
                destination: destination.into(),
            };
            if let Err(err) = stage(root, &entry.path(), &metadata) {
                eprintln!("drive: skipped {:?}: {err:#}", metadata.original_name);
            }
        }
    }
    Ok(())
}

fn stage(root: &Path, path: &Path, metadata: &Submission) -> Result<()> {
    metadata.validate()?;
    let file = regular(path, MAX_SOURCE)?;
    let before = file.metadata()?;
    copy_submission(root, path, metadata, &before, file)
}

fn copy_submission(
    root: &Path,
    path: &Path,
    metadata: &Submission,
    before: &fs::Metadata,
    file: impl Read,
) -> Result<()> {
    let stage = tempfile::Builder::new()
        .prefix("usb-")
        .tempdir_in(root.join("staging"))?;
    let mut output = File::create_new(stage.path().join("payload"))?;
    let size = io::copy(&mut file.take(before.len() + 1), &mut output)?;
    output.sync_all()?;
    drop(output);
    let after = path.symlink_metadata()?;
    ensure!(
        size == before.len()
            && size == after.len()
            && before.dev() == after.dev()
            && before.ino() == after.ino()
            && before.modified()? == after.modified()?
            && (before.ctime(), before.ctime_nsec()) == (after.ctime(), after.ctime_nsec()),
        "drive file changed during copy"
    );
    record(
        stage.path(),
        "metadata.json",
        &serde_json::to_string(metadata)?,
    )?;
    sync(stage.path())?;
    let destination = root.join("inbox").join(stage.path().file_name().unwrap());
    publish(stage.path(), &destination)?;
    let _ = stage.keep();
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn short_read_or_detachment_does_not_publish_a_submission() {
        let root = tempfile::tempdir().unwrap();
        let drive = tempfile::tempdir().unwrap();
        let path = drive.path().join("Title.fb2");
        fs::write(&path, b"abc").unwrap();
        let before = path.metadata().unwrap();
        let metadata = Submission {
            original_name: "Title.fb2".into(),
            source: "usb-drive".into(),
            destination: String::new(),
        };
        let root = root.path();
        fs::create_dir(root.join("staging")).unwrap();
        fs::create_dir(root.join("inbox")).unwrap();
        assert!(copy_submission(root, &path, &metadata, &before, &b"ab"[..]).is_err());
        let open = File::open(&path).unwrap();
        // The open descriptor can still return all the bytes after removal.
        fs::remove_file(&path).unwrap();
        assert!(copy_submission(root, &path, &metadata, &before, open).is_err());
        for dir in ["inbox", "staging"] {
            assert_eq!(fs::read_dir(root.join(dir)).unwrap().count(), 0);
        }
    }
}
