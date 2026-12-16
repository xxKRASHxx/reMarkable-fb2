use std::{
    collections::{HashMap, HashSet},
    fs,
    io::{Cursor, Read},
    process::Command,
};

use base64::{engine::general_purpose::STANDARD, Engine};
use roxmltree::{Document, Node, ParsingOptions};
use zip::{CompressionMethod, ZipArchive};

const SAMPLE: &[u8] = include_bytes!("../../../device-files/SampleFB2.fb2");
const REFERENCE: &[u8] = include_bytes!("../../../device-files/SampleEPUB.epub");
const BIN: &str = env!("CARGO_BIN_EXE_fb2-convert");

struct Epub(HashMap<String, Vec<u8>>);

impl Epub {
    fn open(bytes: &[u8]) -> Self {
        let mut archive = ZipArchive::new(Cursor::new(bytes)).unwrap();
        let mut files = HashMap::new();
        for i in 0..archive.len() {
            let mut entry = archive.by_index(i).unwrap();
            if i == 0 {
                assert_eq!(entry.name(), "mimetype");
                assert_eq!(entry.compression(), CompressionMethod::Stored);
            }
            let mut contents = Vec::new();
            entry.read_to_end(&mut contents).unwrap();
            files.insert(entry.name().to_owned(), contents);
        }
        assert_eq!(files["mimetype"], b"application/epub+zip");
        Self(files)
    }

    fn xml(&self, name: &str) -> Document<'_> {
        let text = std::str::from_utf8(&self.0[name]).unwrap();
        Document::parse_with_options(
            text,
            ParsingOptions {
                allow_dtd: true,
                ..Default::default()
            },
        )
        .unwrap_or_else(|e| panic!("{name}: {e}"))
    }

    fn package(&self) -> Document<'_> {
        let container = self.xml("META-INF/container.xml");
        self.xml(
            first(&container, "rootfile")
                .attribute("full-path")
                .unwrap(),
        )
    }

    fn spine(&self) -> Vec<String> {
        let opf = self.package();
        let mut ids = HashSet::new();
        // epub-builder 0.8.3 gave dc:language and dc:creator the same ID.
        for id in opf.descendants().filter_map(|n| n.attribute("id")) {
            assert!(ids.insert(id), "duplicate package ID: {id}");
        }
        let manifest: HashMap<_, _> = opf
            .descendants()
            .filter(|n| n.has_tag_name("item"))
            .map(|n| (n.attribute("id").unwrap(), n.attribute("href").unwrap()))
            .collect();
        opf.descendants()
            .filter_map(|n| n.attribute("idref"))
            .map(|id| format!("OEBPS/{}", manifest[id]))
            .collect()
    }

    // Resolve both file and fragment; a valid-looking href can land on the wrong chapter.
    fn links(&self, spine: &[String], index: usize) -> Vec<(String, String)> {
        let chapter = self.xml(&spine[index]);
        let mut links = Vec::new();
        for a in chapter.descendants().filter(|n| n.has_tag_name("a")) {
            let href = a.attribute("href").unwrap();
            let destination = if href.starts_with("https://") {
                href.to_string()
            } else {
                let (file, fragment) = href.split_once('#').unwrap_or((href, ""));
                let path = format!("{}/{}", spine[index].rsplit_once('/').unwrap().0, file);
                let target = spine.iter().position(|s| s == &path).unwrap();
                if !fragment.is_empty() {
                    assert!(self
                        .xml(&path)
                        .descendants()
                        .any(|n| n.attribute("id") == Some(fragment)));
                }
                target.to_string()
            };
            links.push((a.text().unwrap().to_string(), destination));
        }
        links
    }
}

fn first<'a>(doc: &'a Document<'_>, tag: &str) -> Node<'a, 'a> {
    doc.descendants()
        .find(|n| n.has_tag_name(tag))
        .unwrap_or_else(|| panic!("no {tag}"))
}

fn body(doc: &Document<'_>) -> String {
    first(doc, "body")
        .descendants()
        .filter(Node::is_text)
        .flat_map(|n| n.text().unwrap().split_whitespace())
        .collect::<Vec<_>>()
        .join(" ")
}

fn convert(bytes: &[u8]) -> Epub {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("Книга 1.fb2");
    fs::write(&input, bytes).unwrap();
    let result = Command::new(BIN)
        .current_dir(dir.path())
        .arg(&input)
        .arg("book.epub")
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(fs::read(input).unwrap(), bytes);
    Epub::open(&fs::read(dir.path().join("book.epub")).unwrap())
}

#[test]
fn sample_matches_reference_story_artwork_and_navigation() {
    let actual = convert(SAMPLE);
    let reference = Epub::open(REFERENCE);
    let spine = actual.spine();
    let original = reference.spine();
    assert_eq!(spine.len(), 5);
    assert_eq!(original.len(), spine.len());
    for field in ["title", "creator", "language"] {
        assert_eq!(
            first(&actual.package(), field).text(),
            first(&reference.package(), field).text()
        );
    }
    for (book, paths) in [(&actual, &spine), (&reference, &original)] {
        let ncx = book.xml("OEBPS/toc.ncx");
        let toc: Vec<_> = ncx
            .descendants()
            .filter_map(|n| n.attribute("src"))
            .map(|src| format!("OEBPS/{src}"))
            .collect();
        assert_eq!(&toc, paths);
    }
    let nav = actual.xml("OEBPS/nav.xhtml");
    let entries: Vec<_> = nav.descendants().filter(|n| n.has_tag_name("a")).collect();
    assert_eq!(entries.len(), spine.len());
    for (i, path) in spine.iter().enumerate() {
        let chapter = actual.xml(path);
        let source = reference.xml(&original[i]);
        assert_eq!(body(&chapter), body(&source));
        assert_eq!(entries[i].text(), first(&source, "title").text());
        assert_eq!(entries[i].attribute("href"), path.strip_prefix("OEBPS/"));
        assert_eq!(actual.links(&spine, i), reference.links(&original, i));
        let src = first(&chapter, "img")
            .attribute("src")
            .unwrap()
            .strip_prefix("../")
            .unwrap();
        let expected = first(&source, "img").attribute("src").unwrap();
        assert_eq!(
            actual.0[&format!("OEBPS/{src}")],
            reference.0[&format!("OEBPS/{expected}")]
        );
    }
}

#[test]
fn cyrillic_nested_targets_notes_and_cover() {
    let reference = Epub::open(REFERENCE);
    let cover = &reference.0["OEBPS/p0.png"];
    for encoding in [encoding_rs::UTF_8, encoding_rs::WINDOWS_1251] {
        let xml = format!(
            r##"<?xml version="1.0" encoding="{}"?>
<FictionBook xmlns:l="http://www.w3.org/1999/xlink">
<description><title-info><author><first-name>Иван</first-name><last-name>Петров</last-name></author>
<book-title>Волна</book-title><lang>ru</lang><coverpage><image l:href="#cover"/></coverpage></title-info></description>
<body><section id="part"><title><p>Часть</p></title>
<section id="one"><title><p>Глава</p></title><p>Море <a type="note" l:href="#n">1</a></p></section>
<section id="two"><title><p>Конец</p></title><p><a l:href="#part">Часть</a> <a l:href="#one">Глава</a></p></section>
</section></body><body name="notes"><section id="n"><p>Примечание</p></section></body>
<binary id="cover" content-type="image/png">{}</binary></FictionBook>"##,
            encoding.name(),
            STANDARD.encode(cover)
        );
        let (bytes, _, errors) = encoding.encode(&xml);
        assert!(!errors);
        let book = convert(&bytes);
        let opf = book.package();
        assert_eq!(first(&opf, "title").text(), Some("Волна"));
        assert_eq!(first(&opf, "creator").text(), Some("Иван Петров"));
        assert_eq!(first(&opf, "language").text(), Some("ru"));
        let image = opf
            .descendants()
            .find(|n| n.attribute("properties") == Some("cover-image"))
            .unwrap();
        assert_eq!(
            &book.0[&format!("OEBPS/{}", image.attribute("href").unwrap())],
            cover
        );
        let spine = book.spine();
        assert_eq!(spine.len(), 4);
        assert_eq!(body(&book.xml(&spine[0])), "Часть");
        assert_eq!(body(&book.xml(&spine[1])), "Глава Море 1");
        let notes = book.xml(&spine[3]);
        assert_eq!(body(&notes), "Примечание");
        assert_eq!(first(&notes, "aside").attribute("id"), Some("n"));
        let nav = book.xml("OEBPS/nav.xhtml");
        let chapter = nav
            .descendants()
            .find(|n| n.has_tag_name("a") && n.text() == Some("Глава"))
            .unwrap();
        assert_eq!(
            chapter.ancestors().filter(|n| n.has_tag_name("ol")).count(),
            2
        );
        assert_eq!(chapter.attribute("href"), spine[1].strip_prefix("OEBPS/"));
        assert_eq!(book.links(&spine, 1), [("1".into(), "3".into())]);
        assert_eq!(
            book.links(&spine, 2),
            [("Часть".into(), "0".into()), ("Глава".into(), "1".into())]
        );
    }
}

#[test]
fn rejects_incomplete_input_and_existing_output() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("input.fb2");
    let output = dir.path().join("output.epub");
    let run = || Command::new(BIN).arg(&input).arg(&output).output().unwrap();
    assert!(!Command::new(BIN).output().unwrap().status.success());
    assert!(!run().status.success());
    for invalid in [
        b"not XML".as_slice(), b"<FictionBook/>", b"<html/>",
        b"<FictionBook><description><title-info/></description><body><section/></body></FictionBook>",
        &SAMPLE[..SAMPLE.len()-25],
    ] {
        fs::write(&input, invalid).unwrap();
        assert!(!run().status.success());
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 1);
    }
    fs::write(&input, SAMPLE).unwrap();
    fs::write(&output, b"annotated book").unwrap();
    assert!(!run().status.success());
    assert_eq!(fs::read(output).unwrap(), b"annotated book");
}

#[test]
fn large_illustrated_book() {
    use std::fmt::Write;
    let reference = Epub::open(REFERENCE);
    let art = &reference.0["OEBPS/p1.png"];
    let encoded = STANDARD.encode(art);
    let mut xml = String::from(
        r#"<FictionBook xmlns:l="http://www.w3.org/1999/xlink"><description><title-info><book-title>Atlas</book-title><lang>en</lang></title-info></description><body>"#,
    );
    for i in 0..1024 {
        write!(
            xml,
            r##"<section><title><p>Plate {i}</p></title><image l:href="#p{i}"/></section>"##
        )
        .unwrap();
    }
    xml.push_str("</body>");
    for i in 0..1024 {
        write!(
            xml,
            r#"<binary id="p{i}" content-type="image/png">{encoded}</binary>"#
        )
        .unwrap();
    }
    xml.push_str("</FictionBook>");
    let book = convert(xml.as_bytes());
    let spine = book.spine();
    assert_eq!(spine.len(), 1024);
    for (i, path) in spine.iter().enumerate() {
        let chapter = book.xml(path);
        assert_eq!(body(&chapter), format!("Plate {i}"));
        let src = first(&chapter, "img")
            .attribute("src")
            .unwrap()
            .strip_prefix("../")
            .unwrap();
        assert_eq!(&book.0[&format!("OEBPS/{src}")], art);
    }
}
