use crate::worker::MAX_OUTPUT;
use anyhow::{ensure, Context, Result};
use roxmltree::Document;
use std::collections::HashMap;
use std::fs::File;
use std::io::{self, Read};
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use zip::{CompressionMethod, ZipArchive};

fn xml(archive: &mut ZipArchive<File>, name: &str) -> Result<String> {
    let mut text = String::new();
    let file = archive.by_name(name)?;
    ensure!(file.size() <= 4 * 1024 * 1024, "oversized {name}");
    file.take(4 * 1024 * 1024 + 1).read_to_string(&mut text)?;
    Ok(text)
}

pub fn validate(path: &Path) -> Result<()> {
    let meta = path.symlink_metadata()?;
    ensure!(
        meta.is_file() && meta.nlink() == 1 && meta.len() <= MAX_OUTPUT,
        "bad output type or size"
    );
    let mut archive = ZipArchive::new(File::open(path)?)?;
    ensure!(archive.len() <= 16_384, "too many entries");
    {
        let first = archive.by_index(0)?;
        ensure!(
            first.name() == "mimetype" && first.compression() == CompressionMethod::Stored,
            "missing stored mimetype"
        );
        let mut mime = Vec::new();
        first.take(32).read_to_end(&mut mime)?;
        ensure!(mime == b"application/epub+zip", "bad mimetype");
    }
    // Read through EOF to verify every CRC, but never extract members to disk.
    let mut budget = 256 * 1024 * 1024;
    for i in 0..archive.len() {
        let entry = archive.by_index(i)?;
        let size = entry.size();
        ensure!(
            size <= budget && entry.enclosed_name().is_some(),
            "invalid ZIP entry"
        );
        ensure!(
            io::copy(&mut entry.take(size + 1), &mut io::sink())? == size,
            "wrong ZIP member size"
        );
        budget -= size;
    }

    let container = xml(&mut archive, "META-INF/container.xml")?;
    let container = Document::parse(&container)?;
    let opf = container
        .descendants()
        .find(|n| n.has_tag_name("rootfile"))
        .and_then(|n| n.attribute("full-path"))
        .context("missing OPF path")?;
    let base = Path::new(opf).parent().context("invalid OPF path")?;
    let package = xml(&mut archive, opf)?;
    let doc = Document::parse(&package)?;
    ensure!(doc.root_element().has_tag_name("package"), "invalid OPF");
    let manifest: HashMap<_, _> = doc
        .descendants()
        .filter(|n| n.has_tag_name("item"))
        .filter_map(|n| Some((n.attribute("id")?, n.attribute("href")?)))
        .collect();
    let spine = doc
        .descendants()
        .find(|n| n.has_tag_name("spine"))
        .context("missing spine")?;
    let mut found = false;
    for item in spine.children().filter(|n| n.has_tag_name("itemref")) {
        let href = item
            .attribute("idref")
            .and_then(|id| manifest.get(id))
            .context("unknown spine item")?;
        let target = base.join(href);
        ensure!(
            archive.by_name(&target.to_string_lossy())?.size() > 0,
            "empty spine item"
        );
        found = true;
    }
    ensure!(found, "empty spine");
    Ok(())
}
