use std::{borrow::Cow, env, fs, path::Path};

use anyhow::{ensure, Context, Result};
use quick_xml::{events::Event, Reader};
use roxmltree::Document;
use tempfile::NamedTempFile;

fn main() -> Result<()> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    ensure!(args.len() == 2, "usage: fb2-convert INPUT.fb2 OUTPUT.epub");
    convert(Path::new(&args[0]), Path::new(&args[1]))
}

fn convert(input: &Path, output: &Path) -> Result<()> {
    ensure!(!output.try_exists()?, "{} already exists", output.display());
    let bytes = fs::read(input).with_context(|| format!("read {}", input.display()))?;
    let book = prepare(&bytes).context("invalid FB2")?;

    // Keep the completed file on the same filesystem, and refuse a destination
    // created by another process even if it appeared during conversion.
    let mut temp = NamedTempFile::new_in(output.parent().context("invalid output path")?)?;
    fb2epub::convert(book.as_bytes(), &mut temp, None, None, false)?;
    temp.as_file().sync_all()?;
    temp.persist_noclobber(output)
        .with_context(|| format!("publish {}", output.display()))?;
    Ok(())
}

fn prepare(bytes: &[u8]) -> Result<Cow<'_, str>> {
    // Decode once, including attributes; never feed a legacy declaration back
    // to the converter after transcoding its contents to UTF-8.
    let mut reader = Reader::from_reader(bytes);
    let start = if matches!(reader.read_event()?, Event::Decl(_)) {
        reader.buffer_position() as usize
    } else {
        0
    };
    let xml = reader.decoder().decode(&bytes[start..])?;

    // fb2epub accepts EOF mid-element and can generate a book with no spine.
    let doc = Document::parse(&xml)?;
    let root = doc.root_element();
    ensure!(root.has_tag_name("FictionBook"), "expected FictionBook");
    let description = root
        .children()
        .find(|n| n.has_tag_name("description"))
        .context("missing description")?;
    ensure!(
        description.children().any(|n| n.has_tag_name("title-info")),
        "missing title-info"
    );
    let body = description
        .next_siblings()
        .find(|n| n.has_tag_name("body"))
        .context("missing body")?;
    ensure!(
        body.children()
            .filter(|n| n.has_tag_name("section"))
            .any(|s| s
                .descendants()
                .any(|n| n.has_tag_name("image") || (n.has_tag_name("p") && n.has_children()))),
        "empty body"
    );

    // fb2epub 0.4.1 pushes a child's ID before flushing the parent's title
    // and intro, swapping their anchors. Finish that content first and keep
    // the children at their original depth inside an untitled wrapper.
    let mut adjusted = String::new();
    let mut last = 0;
    for parent in root.descendants().filter(|n| n.has_tag_name("section")) {
        if let Some(child) = parent.children().find(|n| n.has_tag_name("section")) {
            if child.prev_sibling_element().is_some() {
                let start = child.range().start;
                adjusted.push_str(&xml[last..start]);
                adjusted.push_str("</section><section>");
                last = start;
            }
        }
    }
    if last == 0 {
        return Ok(xml);
    }
    adjusted.push_str(&xml[last..]);
    Ok(Cow::Owned(adjusted))
}
