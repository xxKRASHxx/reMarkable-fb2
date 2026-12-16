use std::fs::{self, File};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant, SystemTime};
use tempfile::TempDir;

const HASH: &str = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
const UUID: &str = "ab77edb7-204c-4698-8e51-4d5ecbb6a821";
const BOOKS: &str = "16672e64-2dcf-4e3d-8954-cd18c2dc9e53";
const FICTION: &str = "fd1c4016-6152-4519-a07c-7e9a30add25e";
const REFERENCE: &[u8] = include_bytes!("../../../device-files/SampleEPUB.epub");

struct Fixture(TempDir);

impl Fixture {
    fn new() -> Self {
        let f = Self(tempfile::tempdir().unwrap());
        fs::set_permissions(f.0.path(), fs::Permissions::from_mode(0o700)).unwrap();
        fs::create_dir(f.path("inbox")).unwrap();
        fs::create_dir(f.path("staging")).unwrap();
        fs::create_dir(f.path("native")).unwrap();
        fs::write(f.path("reference.epub"), REFERENCE).unwrap();
        f.script(
            "converter",
            r#"
            echo "$1" >> conversions
            test "$(cat "$1")" = abc
            cp reference.epub "$2"
        "#,
        );
        f
    }

    fn path(&self, path: &str) -> PathBuf {
        self.0.path().join(path)
    }

    fn job(&self, name: &str) -> PathBuf {
        self.path("jobs").join(HASH).join(name)
    }

    fn private(&self, ext: &str) -> PathBuf {
        self.path(&format!("library/{UUID}.{ext}"))
    }

    fn native(&self, ext: &str) -> PathBuf {
        self.path(&format!("native/{UUID}.{ext}"))
    }

    fn submission(&self, id: &str, name: &str, source: &str, destination: &str, bytes: &[u8]) {
        let dir = self.path("staging").join(id);
        fs::create_dir(&dir).unwrap();
        fs::write(dir.join("payload"), bytes).unwrap();
        fs::write(
            dir.join("metadata.json"),
            serde_json::json!({"originalName": name, "source": source, "destination": destination})
                .to_string(),
        )
        .unwrap();
        fs::rename(dir, self.path("inbox").join(id)).unwrap();
    }

    fn registrar(&self, setup: &str) {
        self.script("register", &format!(r#"
            test "$#" = 5
            test -f "jobs/$2/registering"
            id={UUID}
            parent=$3
            echo import >> calls
            {setup}
            cp "$1" "native/$id.$5"
            printf '{{"type":"DocumentType","parent":"%s","visibleName":"Book"}}' "$parent" > "native/$id.metadata"
            printf '{{"fileType":"%s"}}' "$5" > "native/$id.content"
            echo "$id"
        "#));
    }

    fn receipt(&self) -> serde_json::Value {
        serde_json::from_slice(&fs::read(self.private("metadata")).unwrap()).unwrap()
    }

    fn confirm_deleted(&self, hash: &str) -> bool {
        self.command()
            .args(["--confirm-deleted", UUID, hash])
            .output()
            .unwrap()
            .status
            .success()
    }

    fn script(&self, name: &str, body: &str) {
        let path = self.path(name);
        fs::write(&path, format!("#!/bin/sh\nset -eu\n{body}\n")).unwrap();
        fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();
    }

    fn publish(&self, name: &str) {
        fs::write(self.path("staging/upload.part"), b"abc").unwrap();
        fs::rename(
            self.path("staging/upload.part"),
            self.path("inbox").join(name),
        )
        .unwrap();
    }

    fn command(&self) -> Command {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_fb2d"));
        cmd.current_dir(self.0.path()).args([
            "--root",
            ".",
            "--library",
            "native",
            "--converter",
            "./converter",
        ]);
        if self.path("register").exists() {
            cmd.args(["--registrar", "./register"]);
        }
        cmd
    }

    fn once(&self) {
        let result = self
            .command()
            .args(["--once", "--timeout-secs", "1"])
            .output()
            .unwrap();
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
    }

    fn retry(&self) {
        File::options()
            .write(true)
            .open(self.job("error.txt"))
            .unwrap()
            .set_modified(SystemTime::UNIX_EPOCH)
            .unwrap();
        self.once();
    }
}

struct Running(Child);
impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn wait_for(path: &Path) {
    let start = Instant::now();
    while !path.exists() {
        assert!(start.elapsed() < Duration::from_secs(6), "missing {path:?}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

#[test]
fn live_watch_requires_rename_and_excludes_a_second_daemon() {
    let f = Fixture::new();
    let mut daemon = Running(f.command().stderr(Stdio::piped()).spawn().unwrap());
    let mut stderr = BufReader::new(daemon.0.stderr.take().unwrap());
    let mut line = String::new();
    stderr.read_line(&mut line).unwrap();
    assert!(line.starts_with("watching "), "{line}");
    assert!(!f.command().arg("--once").output().unwrap().status.success());
    fs::write(f.path("inbox/unfinished.fb2"), "partial").unwrap();
    f.publish("part.fb2.tmp");
    f.publish("Книга 1.fb2");
    wait_for(&f.job("book.epub"));
    assert!(f.path("inbox/unfinished.fb2").exists());
    assert!(f.path("inbox/part.fb2.tmp").exists());
    assert_eq!(fs::read_dir(f.path("jobs")).unwrap().count(), 1);
}

#[test]
fn startup_recovers_claim_deduplicates_then_imports_once() {
    let f = Fixture::new();
    fs::write(f.path("pending.fb2"), "abc").unwrap();
    f.publish("duplicate.fb2");
    f.once();
    assert_eq!(fs::read(f.job("original.fb2")).unwrap(), b"abc");
    assert_eq!(fs::read(f.job("book.epub")).unwrap(), REFERENCE);
    assert!(!f.job("imported.uuid").exists());
    f.registrar(&format!(
        r#"
        test "$1" = "$PWD/jobs/{HASH}/book.epub"
        test "$2" = "{HASH}"
        test -z "$3"
        test "$5" = epub
    "#
    ));
    f.once();
    assert_eq!(f.receipt()["sha256"], HASH);
    assert!(!f.job("").exists());
    assert_eq!(fs::read(f.private("fb2")).unwrap(), b"abc");
    assert_eq!(
        fs::canonicalize(f.private("epub")).unwrap(),
        f.native("epub")
    );
    assert_eq!(fs::read(f.native("epub")).unwrap(), REFERENCE);
    fs::write(f.native("rm"), b"annotated").unwrap();
    f.publish("again.fb2");
    f.once();
    assert_eq!(fs::read(f.native("rm")).unwrap(), b"annotated");
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
    assert_eq!(
        fs::read_to_string(f.path("conversions"))
            .unwrap()
            .lines()
            .count(),
        1
    );
}

#[test]
fn late_registrar_waits_without_intent_or_exhausting_retries() {
    let f = Fixture::new();
    f.script(
        "register",
        &format!(
            r#"
            if [ "$#" = 1 ] && [ "$1" = --ready ]; then
                test ! -e jobs/{HASH}/registering
                echo probe >> probes
                test -f online || exit 75
                exit 0
            fi
            test "$#" = 5 && test "$3" = "{BOOKS}"
            test -f jobs/{HASH}/registering
            echo import >> calls
            cp "$1" native/{UUID}.epub
            echo '{{"type":"DocumentType","parent":"{BOOKS}"}}' > native/{UUID}.metadata
            echo '{{"fileType":"epub"}}' > native/{UUID}.content
            echo {UUID}
            "#
        ),
    );
    fs::remove_dir(f.path("native")).unwrap();
    f.submission("one", "book.fb2", "local", BOOKS, b"abc");
    let run = || {
        let result = f
            .command()
            .args(["--once", "--wait-for-registrar"])
            .output()
            .unwrap();
        assert!(result.status.success(), "{:?}", result.stderr);
    };
    for _ in 0..4 {
        run();
        assert!(f.job("book.epub").exists());
        assert!(!f.job("registering").exists());
        assert!(!f.job("error.txt").exists());
        assert!(!f.path("calls").exists());
    }
    fs::create_dir(f.path("native")).unwrap();
    fs::write(
        f.path(&format!("native/{BOOKS}.metadata")),
        r#"{"type":"CollectionType","parent":"","visibleName":"Books"}"#,
    )
    .unwrap();
    File::create(f.path("online")).unwrap();
    run();
    assert_eq!(f.receipt()["sha256"], HASH);
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
    assert_eq!(
        fs::read_to_string(f.path("probes"))
            .unwrap()
            .lines()
            .count(),
        5
    );
}

#[test]
fn lost_reply_after_native_write_never_repeats_on_restart() {
    let f = Fixture::new();
    f.script(
        "register",
        &format!(
            r#"
            if [ "$1" = --ready ]; then echo probe >> calls; exit 0; fi
            echo import >> calls
            cp "$1" native/{UUID}.epub
            echo '{{"type":"DocumentType","parent":""}}' > native/{UUID}.metadata
            echo '{{"fileType":"epub"}}' > native/{UUID}.content
            exit 1
            "#
        ),
    );
    for name in ["first.fb2", "duplicate.fb2"] {
        f.publish(name);
        let status = f
            .command()
            .args(["--once", "--wait-for-registrar"])
            .status()
            .unwrap();
        assert!(status.success());
        assert!(f.job("registering").exists());
        assert!(!f.job("registered").exists());
        assert!(!f.private("metadata").exists());
        assert_eq!(fs::read(f.native("epub")).unwrap(), REFERENCE);
    }
    assert_eq!(
        fs::read_to_string(f.path("calls")).unwrap(),
        "probe\nimport\n"
    );
}

#[test]
fn interrupted_registration_never_replays_without_reconciliation() {
    let f = Fixture::new();
    f.script(
        "register",
        "echo import >> calls; touch started; exec sleep 60",
    );
    f.publish("input.fb2");
    let daemon = Running(f.command().spawn().unwrap());
    wait_for(&f.path("started"));
    drop(daemon);
    f.once();
    assert!(f.job("registering").exists());
    assert!(!f.job("imported.uuid").exists());
    // An operator has now verified the existing entry's UUID.
    fs::write(f.native("epub"), REFERENCE).unwrap();
    fs::write(
        f.native("metadata"),
        r#"{"type":"DocumentType","parent":""}"#,
    )
    .unwrap();
    fs::write(f.native("content"), r#"{"fileType":"epub"}"#).unwrap();
    fs::write(f.job("imported.uuid"), UUID).unwrap();
    fs::remove_file(f.job("registering")).unwrap();
    f.once();
    assert_eq!(f.receipt()["originalName"], "input.fb2");
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
}

#[test]
fn only_explicit_negative_acknowledgement_allows_retry() {
    let f = Fixture::new();
    f.script("register", "echo absent >> calls; exit 75");
    f.publish("input.fb2");
    f.once();
    assert!(!f.job("registering").exists());
    f.registrar("");
    f.retry();
    assert_eq!(
        fs::read_to_string(f.path("calls")).unwrap(),
        "absent\nimport\n"
    );
    assert!(f.private("metadata").exists());
    assert!(!f.job("error.txt").exists());
}

#[test]
fn ambiguous_receipts_are_quarantined_even_on_duplicate_drop() {
    for reply in [
        format!("echo {UUID}; exit 1"),
        "echo malformed".into(),
        "exec sleep 60".into(),
    ] {
        let f = Fixture::new();
        f.script("register", &format!("echo import >> calls; {reply}"));
        f.publish("input.fb2");
        f.once();
        assert!(f.job("registering").exists());
        assert!(!f.job("imported.uuid").exists());
        f.publish("again.fb2");
        f.retry();
        assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
    }
}

#[test]
fn invalid_output_stops_after_three_attempts_and_keeps_original() {
    let f = Fixture::new();
    f.script("converter", r#"echo run >> runs; echo invalid > "$2""#);
    f.script("register", "touch called");
    f.publish("input.fb2");
    f.once();
    for _ in 0..3 {
        f.retry();
    }
    assert_eq!(
        fs::read_to_string(f.path("runs")).unwrap(),
        "run\nrun\nrun\n"
    );
    assert_eq!(fs::read(f.job("original.fb2")).unwrap(), b"abc");
    assert!(!f.job("book.epub").exists());
    assert!(!f.path("called").exists());
}

#[test]
fn timeout_and_stale_output_recover_without_publishing_partials() {
    let f = Fixture::new();
    f.script("converter", r#"echo partial > "$2"; exec sleep 60"#);
    f.publish("input.fb2");
    f.once();
    assert!(fs::read_to_string(f.job("error.txt"))
        .unwrap()
        .contains("timed out"));
    assert!(!f.job("book.epub").exists());
    fs::create_dir(f.job("converting")).unwrap();
    fs::write(f.job("converting/output.epub"), "stale").unwrap();
    fs::write(f.job("converting/.tmp"), "partial").unwrap();
    f.script("converter", r#"test ! -e "$2"; cp reference.epub "$2""#);
    f.retry();
    assert_eq!(fs::read(f.job("book.epub")).unwrap(), REFERENCE);
    assert!(!f.job("converting").exists());
}

#[test]
fn ignores_links_and_quarantines_oversized_or_empty_inputs() {
    let f = Fixture::new();
    symlink(f.path("reference.epub"), f.path("inbox/link.fb2")).unwrap();
    File::create(f.path("inbox/empty.fb2")).unwrap();
    File::create(f.path("inbox/huge.fb2"))
        .unwrap()
        .set_len(64 * 1024 * 1024 + 1)
        .unwrap();
    f.once();
    assert!(f.path("inbox/link.fb2").is_symlink());
    assert_eq!(fs::read_dir(f.path("rejected")).unwrap().count(), 2);
    assert_eq!(fs::read_dir(f.path("jobs")).unwrap().count(), 0);
}

#[test]
fn validates_sample_before_publishing_with_default_sibling_converter() {
    let f = Fixture::new();
    fs::copy(env!("CARGO_BIN_EXE_fb2d"), f.path("fb2d")).unwrap();
    // Allow an end-to-end run with a separately built host converter. The
    // daemon-only test suite uses the checked-in reference on its own.
    if let Some(executable) = std::env::var_os("FB2D_TEST_CONVERTER") {
        symlink(executable, f.path("fb2-convert")).unwrap();
    } else {
        f.script("fb2-convert", r#"cp reference.epub "$2""#);
    }
    let sample = include_bytes!("../../../device-files/SampleFB2.fb2");
    fs::write(f.path("staging/sample.part"), sample).unwrap();
    fs::rename(f.path("staging/sample.part"), f.path("inbox/sample.fb2")).unwrap();
    let status = Command::new(f.path("fb2d"))
        .current_dir(f.0.path())
        .args(["--root", ".", "--once"])
        .status()
        .unwrap();
    assert!(status.success());
    let job = fs::read_dir(f.path("jobs"))
        .unwrap()
        .next()
        .unwrap()
        .unwrap()
        .path();
    assert_eq!(fs::read(job.join("original.fb2")).unwrap(), sample);
    assert!(job.join("book.epub").exists());
    assert!(!job.join("imported.uuid").exists());
}

#[test]
fn rechecks_queued_epub_before_registration_without_replacing_it() {
    let f = Fixture::new();
    f.publish("input.fb2");
    f.once();
    fs::write(f.job("book.epub"), &REFERENCE[..REFERENCE.len() / 2]).unwrap();
    f.script("register", "touch called");
    f.once();
    assert!(f.job("error.txt").exists());
    assert!(!f.path("called").exists());
    assert_eq!(
        fs::read(f.job("book.epub")).unwrap(),
        &REFERENCE[..REFERENCE.len() / 2]
    );
}

#[test]
fn rejects_missing_spine_targets_and_bad_member_checksums() {
    use zip::{write::SimpleFileOptions, CompressionMethod, ZipWriter};

    for corrupt in [false, true] {
        let f = Fixture::new();
        let mut zip = ZipWriter::new(std::io::Cursor::new(Vec::new()));
        let stored = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);
        for (path, text) in [
            ("mimetype", "application/epub+zip"),
            (
                "META-INF/container.xml",
                r#"<container><rootfile full-path="book.opf"/></container>"#,
            ),
            (
                "book.opf",
                r#"<package><manifest><item id="c" href="chapter.xhtml"/></manifest><spine><itemref idref="c"/></spine></package>"#,
            ),
        ] {
            zip.start_file(path, stored).unwrap();
            zip.write_all(text.as_bytes()).unwrap();
        }
        if corrupt {
            zip.start_file("chapter.xhtml", stored).unwrap();
            zip.write_all(b"<html/>").unwrap();
        }
        let mut bytes = zip.finish().unwrap().into_inner();
        if corrupt {
            let offset = bytes.windows(7).position(|s| s == b"<html/>").unwrap();
            bytes[offset] ^= 1;
        }
        fs::write(f.path("reference.epub"), bytes).unwrap();
        f.publish("input.fb2");
        f.once();
        assert!(!f.job("book.epub").exists());
        assert!(fs::read_to_string(f.job("error.txt"))
            .unwrap()
            .contains("invalid converter output"));
    }
}

#[test]
fn recovers_whole_directory_claim_and_deduplicates_across_sources() {
    let f = Fixture::new();
    f.submission("web-123", "Книга.FB2", "web", "", b"abc");
    fs::rename(f.path("inbox/web-123"), f.path("pending")).unwrap();
    f.submission("demo-456", "Sample.fb2", "demo", "Books", b"abc");
    f.registrar(r#"test "$4" = "Книга.FB2""#);
    f.once();
    let receipt = f.receipt();
    assert_eq!(receipt.as_object().unwrap().len(), 6);
    assert_eq!(receipt["source"], "web");
    assert_eq!(receipt["originalName"], "Книга.FB2");
    assert_eq!(receipt["originalFormat"], "fb2");
    assert_eq!(receipt["targetFormat"], "epub");
    assert_eq!(receipt["sha256"], HASH);
    assert!(receipt["importedAt"].as_str().unwrap().ends_with('Z'));
    assert!(fs::read_to_string(f.private("metadata"))
        .unwrap()
        .contains(&format!("\"sha256\":\"{HASH}\"")));
    assert_eq!(fs::read_dir(f.path("library")).unwrap().count(), 3);
    assert_eq!(fs::read_dir(f.path("jobs")).unwrap().count(), 0);
    assert_eq!(fs::read_dir(f.path("inbox")).unwrap().count(), 0);
    f.submission("local-9", "other.fb2", "local", BOOKS, b"abc");
    f.once();
    assert_eq!(f.receipt(), receipt);
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
}

#[test]
fn rejects_invalid_submissions_without_running_a_worker() {
    let f = Fixture::new();
    for (id, name, source, dest) in [
        ("bad-name", "../book.fb2", "local", ""),
        ("bad-format", "book.fb2.zip", "local", ""),
        ("bad-source", "book.fb2", "drive", ""),
        ("absolute", "book.fb2", "web", "/Books"),
        ("parent", "book.fb2", "web", "Books/../Other"),
        ("double", "book.fb2", "web", "Books//Other"),
        ("bad.id", "book.fb2", "web", ""),
    ] {
        f.submission(id, name, source, dest, b"abc");
    }
    for id in ["incomplete", "link", "hardlink", "extra"] {
        f.submission(id, "book.fb2", "demo", "", b"abc");
        let dir = f.path("inbox").join(id);
        if id == "extra" {
            fs::write(dir.join("imported.uuid"), UUID).unwrap();
        } else {
            fs::remove_file(dir.join("payload")).unwrap();
            if id == "link" {
                symlink(f.path("reference.epub"), dir.join("payload")).unwrap();
            } else if id == "hardlink" {
                fs::hard_link(f.path("reference.epub"), dir.join("payload")).unwrap();
            }
        }
    }
    f.once();
    assert_eq!(fs::read_dir(f.path("rejected")).unwrap().count(), 11);
    assert_eq!(fs::read_dir(f.path("jobs")).unwrap().count(), 0);
    assert!(!f.path("conversions").exists());
}

#[test]
fn native_formats_pass_through_unchanged_with_only_a_receipt() {
    let f = Fixture::new();
    f.registrar(&format!(
        r#"
        case "$5" in
            epub) id={UUID} ;;
            pdf) id={BOOKS} ;;
            rmdoc) id={FICTION} ;;
            *) exit 1 ;;
        esac
        test "$1" = "$PWD/jobs/$2/original.$5"
    "#
    ));
    let cases = [
        ("epub", UUID, REFERENCE),
        ("pdf", BOOKS, b"%PDF-test"),
        ("rmdoc", FICTION, b"rmdoc-test"),
    ];
    for (ext, _, bytes) in cases {
        f.submission(ext, &format!("Document.{ext}"), "local", "", bytes);
    }
    f.once();
    for (ext, id, bytes) in cases {
        assert_eq!(
            fs::read(f.path(&format!("native/{id}.{ext}"))).unwrap(),
            bytes
        );
        let value: serde_json::Value =
            serde_json::from_slice(&fs::read(f.path(&format!("library/{id}.metadata"))).unwrap())
                .unwrap();
        assert_eq!(value["targetFormat"], ext);
        assert_eq!(value["originalFormat"], ext);
    }
    assert_eq!(fs::read_dir(f.path("library")).unwrap().count(), 3);
    assert_eq!(fs::read_dir(f.path("jobs")).unwrap().count(), 0);
    assert!(!f.path("conversions").exists());
}

#[test]
fn drive_scan_is_read_only_preserves_paths_and_reconnects_without_duplicates() {
    let f = Fixture::new();
    let source = f.path("drive/Import/Books/Fiction/Title.FB2");
    fs::create_dir_all(source.parent().unwrap()).unwrap();
    fs::write(&source, b"abc").unwrap();
    fs::write(f.path("drive/ignored.fb2"), b"outside Import").unwrap();
    fs::write(f.path("drive/Import/unclosed.fb2.part"), b"partial").unwrap();
    symlink(f.path("reference.epub"), f.path("drive/Import/link.epub")).unwrap();
    symlink(f.path("native"), f.path("drive/Import/outside")).unwrap();
    fs::write(f.path("native/ignored.fb2"), b"not imported").unwrap();
    f.registrar(&format!(r#"
        test "$3" = Books/Fiction
        test "$4" = Title.FB2
        echo '{{"type":"CollectionType","parent":"","visibleName":"Books"}}' > native/{BOOKS}.metadata
        echo '{{"type":"CollectionType","parent":"{BOOKS}","visibleName":"Fiction"}}' > native/{FICTION}.metadata
        parent={FICTION}
    "#));
    let scan = || {
        f.command()
            .args(["--import-drive", "drive"])
            .output()
            .unwrap()
    };
    assert!(scan().status.success());
    assert_eq!(f.receipt()["source"], "usb-drive");
    assert_eq!(fs::read(&source).unwrap(), b"abc");
    fs::rename(f.path("drive"), f.path("gone")).unwrap();
    assert!(!scan().status.success());
    fs::rename(f.path("gone"), f.path("drive")).unwrap();
    let repeated = scan();
    assert!(repeated.status.success());
    assert!(String::from_utf8_lossy(&repeated.stderr).contains("My files/Books/Fiction/Book"));
    f.submission("web-duplicate", "again.fb2", "web", "", b"abc");
    f.once();
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
    assert_eq!(fs::read_dir(f.path("staging")).unwrap().count(), 0);
    assert_eq!(fs::read_dir(f.path("jobs")).unwrap().count(), 0);
    assert_eq!(fs::read(&source).unwrap(), b"abc");
}

#[test]
fn never_accepts_a_conflicting_parent_payload_or_type_or_an_ambiguous_match() {
    for setup in [
        format!("parent={FICTION}"),
        format!("cp \"$1\" native/{FICTION}.epub"),
        format!("cp \"$1\" native/{UUID}.epub; echo '{{\"type\":\"DocumentType\",\"parent\":\"\"}}' >native/{UUID}.metadata; echo '{{\"fileType\":\"pdf\"}}' >native/{UUID}.content; echo {UUID}; exit 0"),
        format!("echo changed >native/{UUID}.epub; echo {UUID}; exit 0"),
        format!("echo {UUID}; exit 0"),
    ] {
        let f = Fixture::new();
        f.registrar(&setup);
        f.publish("book.fb2");
        f.once();
        f.once();
        assert!(f.job("registering").exists());
        assert!(f.job("error.txt").exists());
        assert!(!f.private("metadata").exists());
        assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
    }
}

#[test]
fn detects_folder_replacement_and_refuses_missing_or_trashed_uuid() {
    let f = Fixture::new();
    fs::write(
        f.path(&format!("native/{BOOKS}.metadata")),
        r#"{"type":"CollectionType","parent":"","visibleName":"Books"}"#,
    )
    .unwrap();
    f.registrar(&format!(
        "mv native/{BOOKS}.metadata native/{FICTION}.metadata; parent={FICTION}"
    ));
    f.submission("one", "book.fb2", "local", "Books", b"abc");
    f.once();
    assert!(f.job("registering").exists());
    assert!(!f.private("metadata").exists());
    assert!(fs::read_to_string(f.job("error.txt"))
        .unwrap()
        .contains("destination changed"));
    for trashed in [false, true] {
        let f = Fixture::new();
        if trashed {
            fs::write(
                f.path(&format!("native/{BOOKS}.metadata")),
                r#"{"type":"CollectionType","parent":"trash","visibleName":"Books"}"#,
            )
            .unwrap();
        }
        f.registrar("");
        f.submission("one", "book.fb2", "web", BOOKS, b"abc");
        f.once();
        assert!(f.job("error.txt").exists());
        assert!(!f.path("calls").exists());
    }
}

#[test]
fn migration_recovers_interrupted_commits_and_holds_conflicts_without_replay() {
    let f = Fixture::new();
    f.registrar("exit 1");
    fs::create_dir_all(f.job("")).unwrap();
    fs::write(f.job("original.fb2"), b"abc").unwrap();
    fs::write(f.job("book.epub"), REFERENCE).unwrap();
    fs::write(f.job("imported.uuid"), UUID).unwrap();
    f.once();
    assert!(f.job("imported.uuid").exists());
    assert!(!f.private("metadata").exists());
    fs::write(f.native("epub"), REFERENCE).unwrap();
    fs::write(f.native("content"), r#"{"fileType":"epub"}"#).unwrap();
    fs::write(
        f.native("metadata"),
        r#"{"type":"DocumentType","parent":""}"#,
    )
    .unwrap();
    fs::write(f.private("fb2"), b"conflict").unwrap();
    f.once();
    assert_eq!(fs::read(f.private("fb2")).unwrap(), b"conflict");
    assert!(f.job("imported.uuid").exists());
    fs::write(f.private("fb2"), b"abc").unwrap();
    symlink(f.native("epub"), f.private("epub")).unwrap();
    f.once();
    assert!(!f.job("").exists());
    for field in ["source", "originalName", "importedAt"] {
        assert!(f.receipt().get(field).unwrap().is_null());
    }
    let receipt = fs::read(f.private("metadata")).unwrap();
    // A committed receipt plus retained job is a cleanup, not a retry.
    fs::create_dir_all(f.job("")).unwrap();
    fs::write(f.job("original.fb2"), b"abc").unwrap();
    fs::write(f.job("imported.uuid"), UUID).unwrap();
    f.once();
    assert!(!f.job("").exists());
    assert_eq!(fs::read(f.private("metadata")).unwrap(), receipt);
    assert!(!f.path("calls").exists());
    assert!(!f.path("conversions").exists());
}

#[test]
fn moves_trash_restore_and_broken_links_never_authorize_deletion() {
    let f = Fixture::new();
    f.registrar("");
    f.publish("book.fb2");
    f.once();
    let receipt = f.receipt();
    fs::write(
        f.path(&format!("native/{BOOKS}.metadata")),
        r#"{"type":"CollectionType","parent":"","visibleName":"Books"}"#,
    )
    .unwrap();
    for (parent, location) in [
        (BOOKS, "My files/Books/Renamed"),
        ("trash", "Trash/Renamed"),
        ("", "My files/Renamed"),
    ] {
        fs::write(
            f.native("metadata"),
            serde_json::json!({"parent": parent, "visibleName":"Renamed", "type":"DocumentType"})
                .to_string(),
        )
        .unwrap();
        f.publish("repeat.fb2");
        let result = f.command().arg("--once").output().unwrap();
        assert!(result.status.success());
        assert!(String::from_utf8_lossy(&result.stderr).contains(location));
        assert!(!f.confirm_deleted(HASH));
        assert_eq!(f.receipt(), receipt);
    }
    for ext in ["epub", "metadata", "content"] {
        fs::remove_file(f.native(ext)).unwrap();
    }
    assert!(f.private("epub").is_symlink() && !f.private("epub").exists());
    f.publish("again.fb2");
    f.once();
    assert_eq!(f.receipt(), receipt);
    assert_eq!(fs::read(f.private("fb2")).unwrap(), b"abc");
    assert!(!f.confirm_deleted(&"0".repeat(64)));
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
    let state = f.path(&format!("registration/{HASH}/requested"));
    fs::create_dir_all(&state).unwrap();
    fs::remove_file(f.private("epub")).unwrap();
    symlink(f.path("reference.epub"), f.private("epub")).unwrap();
    assert!(!f.confirm_deleted(HASH));
    assert!(state.exists());
    assert!(f.private("epub").is_symlink());
    assert_eq!(fs::read(f.private("fb2")).unwrap(), b"abc");
    fs::remove_file(f.private("epub")).unwrap();
    symlink(f.native("epub"), f.private("epub")).unwrap();
    assert!(f.confirm_deleted(HASH));
    assert_eq!(fs::read(f.path("reference.epub")).unwrap(), REFERENCE);
    assert!(!state.exists());
    assert_eq!(fs::read_dir(f.path("library")).unwrap().count(), 0);
    f.publish("deliberate.fb2");
    f.once();
    assert_eq!(f.receipt()["originalName"], "deliberate.fb2");
    assert_eq!(
        fs::read_to_string(f.path("calls")).unwrap(),
        "import\nimport\n"
    );
}

#[test]
fn tombstone_requires_confirmation_and_survives_deliberate_reimport() {
    let f = Fixture::new();
    f.registrar("");
    f.publish("first.fb2");
    f.once();
    let receipt = f.receipt();
    for ext in ["epub", "metadata", "content"] {
        fs::remove_file(f.native(ext)).unwrap();
    }
    // Synthetic timestamp, not a deletion credential or a byte-count rule.
    let marker = b"Wed Dec 16 14:26:00 2026";
    fs::write(f.native("tombstone"), marker).unwrap();
    f.once();
    f.publish("duplicate.fb2");
    f.once();
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
    assert!(!f.confirm_deleted(&"0".repeat(64)));
    fs::create_dir(f.job("")).unwrap();
    assert!(!f.confirm_deleted(HASH));
    fs::remove_dir(f.job("")).unwrap();
    assert_eq!(f.receipt(), receipt);
    assert_eq!(fs::read(f.private("fb2")).unwrap(), b"abc");
    assert!(f.private("epub").is_symlink());

    assert!(f.confirm_deleted(HASH));
    assert_eq!(fs::read_dir(f.path("library")).unwrap().count(), 0);
    f.registrar(&format!("id={FICTION}"));
    f.publish("deliberate.fb2");
    f.once();
    f.once();
    assert_eq!(
        fs::read(f.path(&format!("library/{FICTION}.fb2"))).unwrap(),
        b"abc"
    );
    assert_eq!(fs::read(f.native("tombstone")).unwrap(), marker);
    assert_eq!(
        fs::read_to_string(f.path("calls")).unwrap(),
        "import\nimport\n"
    );
}

#[test]
fn tombstone_never_masks_native_remnants_or_links() {
    let f = Fixture::new();
    f.registrar("");
    f.publish("book.fb2");
    f.once();
    let receipt = f.receipt();
    let marker = f.native("tombstone");
    fs::write(&marker, b"Wed Dec 16 14:26:00 2026").unwrap();
    let other = f.path("other");
    fs::create_dir(&other).unwrap();
    let stale = other.join(format!("{UUID}.tombstone"));
    fs::copy(&marker, &stale).unwrap();
    assert!(!f
        .command()
        .args(["--library", "other", "--confirm-deleted", UUID, HASH])
        .output()
        .unwrap()
        .status
        .success());
    for ext in ["epub", "content", "metadata"] {
        assert!(!f.confirm_deleted(HASH));
        fs::remove_file(f.native(ext)).unwrap();
    }
    for name in ["", ".rm", ".tombstone.tmp", ".tombstone.backup"] {
        let remnant = f.path(&format!("native/{UUID}{name}"));
        fs::create_dir(&remnant).unwrap();
        assert!(!f.confirm_deleted(HASH));
        fs::remove_dir(remnant).unwrap();
    }
    fs::remove_file(&marker).unwrap();
    fs::create_dir(&marker).unwrap();
    assert!(!f.confirm_deleted(HASH));
    fs::remove_dir(&marker).unwrap();
    symlink(&stale, &marker).unwrap();
    assert!(!f.confirm_deleted(HASH));
    fs::remove_file(&marker).unwrap();
    fs::hard_link(&stale, &marker).unwrap();
    assert!(!f.confirm_deleted(HASH));
    fs::remove_file(&marker).unwrap();
    File::create(&marker).unwrap();
    assert!(!f.confirm_deleted(HASH));
    assert_eq!(f.receipt(), receipt);
    assert_eq!(fs::read(f.private("fb2")).unwrap(), b"abc");
    assert!(f.private("epub").is_symlink());
    assert_eq!(fs::read(stale).unwrap(), b"Wed Dec 16 14:26:00 2026");
}

#[test]
fn default_xochitl_path_uses_a_relative_link_and_reconciles_after_a_conflict() {
    let f = Fixture::new();
    let root = f.path("remarkable-fb2");
    fs::create_dir(&root).unwrap();
    fs::set_permissions(&root, fs::Permissions::from_mode(0o700)).unwrap();
    fs::create_dir_all(f.path("remarkable/xochitl")).unwrap();
    fs::create_dir(root.join("inbox")).unwrap();
    fs::create_dir(root.join("library")).unwrap();
    fs::write(root.join("inbox/test.fb2"), b"abc").unwrap();
    let link = root.join(format!("library/{UUID}.epub"));
    fs::write(&link, b"unrelated").unwrap();
    f.script(
        "register",
        &format!(
            r#"
        echo import >> calls
        cp "$1" remarkable/xochitl/{UUID}.epub
        echo '{{"type":"DocumentType","parent":""}}' >remarkable/xochitl/{UUID}.metadata
        echo '{{"fileType":"epub"}}' >remarkable/xochitl/{UUID}.content
        echo {UUID}
    "#
        ),
    );
    let run = || {
        let result = Command::new(env!("CARGO_BIN_EXE_fb2d"))
            .current_dir(f.0.path())
            .args([
                "--once",
                "--root",
                "remarkable-fb2",
                "--registrar",
                "./register",
                "--converter",
                "./converter",
            ])
            .output()
            .unwrap();
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
    };
    run();
    let job = root.join("jobs").join(HASH);
    assert!(job.join("registering").exists() && job.join("registered").exists());
    assert_eq!(fs::read(&link).unwrap(), b"unrelated");
    assert!(!link.with_extension("metadata").exists());
    assert_eq!(fs::read(link.with_extension("fb2")).unwrap(), b"abc");
    fs::remove_file(&link).unwrap();
    run();
    assert!(!job.exists());
    assert!(link.with_extension("metadata").exists());
    assert_eq!(
        fs::read_link(&link).unwrap(),
        PathBuf::from(format!("../../remarkable/xochitl/{UUID}.epub"))
    );
    assert_eq!(fs::read(&link).unwrap(), REFERENCE);
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
}

#[test]
fn an_orphaned_original_never_authorizes_another_registration() {
    let f = Fixture::new();
    f.registrar("");
    fs::create_dir(f.path("library")).unwrap();
    fs::write(f.private("fb2"), b"abc").unwrap();
    f.publish("book.fb2");
    f.once();
    assert!(f.job("error.txt").exists());
    assert_eq!(fs::read(f.private("fb2")).unwrap(), b"abc");
    assert!(!f.path("calls").exists());
    assert!(!f.path("conversions").exists());
}

#[test]
fn damaged_archive_does_not_block_unrelated_submissions() {
    let f = Fixture::new();
    f.registrar("");
    f.publish("first.fb2");
    f.once();
    fs::write(f.private("fb2"), b"damaged").unwrap();
    f.publish("another.fb2");
    f.submission("other", "Other.pdf", "local", "", b"%PDF-other");
    f.registrar(&format!("id={BOOKS}"));
    f.once();
    assert_eq!(fs::read(f.private("fb2")).unwrap(), b"damaged");
    assert_eq!(
        fs::read(f.path(&format!("native/{BOOKS}.pdf"))).unwrap(),
        b"%PDF-other"
    );
    assert!(f.path(&format!("library/{BOOKS}.metadata")).exists());
    let held = fs::read_dir(f.path("rejected"))
        .unwrap()
        .next()
        .unwrap()
        .unwrap();
    assert_eq!(fs::read(held.path().join("payload")).unwrap(), b"abc");
    assert!(!f.path("pending").exists());
    f.once();
    assert_eq!(
        fs::read_to_string(f.path("calls")).unwrap(),
        "import\nimport\n"
    );
}

#[test]
fn pass_through_receipt_cannot_discard_the_last_good_copy() {
    let f = Fixture::new();
    f.registrar("");
    f.submission("first", "Doc.pdf", "local", "", b"abc");
    f.once();
    let receipt = f.receipt();
    // Recreate a crash after receipt publication but before job retirement.
    f.submission("retained", "Doc.pdf", "local", "", b"abc");
    fs::rename(f.path("inbox/retained"), f.job("")).unwrap();
    fs::rename(f.job("payload"), f.job("original.pdf")).unwrap();
    fs::write(f.job("registered"), UUID).unwrap();
    fs::write(f.job("registering"), format!("{HASH}\n\n{HASH}\n")).unwrap();
    fs::remove_file(f.native("pdf")).unwrap();
    f.once();
    assert_eq!(fs::read(f.job("original.pdf")).unwrap(), b"abc");
    fs::write(f.native("pdf"), b"bad").unwrap();
    f.once();
    assert_eq!(fs::read(f.job("original.pdf")).unwrap(), b"abc");
    fs::write(f.native("pdf"), b"abc").unwrap();
    f.once();
    assert!(!f.job("").exists());
    fs::remove_file(f.native("pdf")).unwrap();
    f.submission("repeat", "Doc.pdf", "usb-drive", "", b"abc");
    f.once();
    let held = fs::read_dir(f.path("rejected"))
        .unwrap()
        .next()
        .unwrap()
        .unwrap();
    assert_eq!(fs::read(held.path().join("payload")).unwrap(), b"abc");
    assert_eq!(f.receipt(), receipt);
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
    assert!(!f.path("conversions").exists());
}

#[test]
fn modern_response_without_its_intent_cannot_commit() {
    let f = Fixture::new();
    f.registrar(&format!("parent={BOOKS}"));
    f.publish("input.fb2");
    f.once();
    let intent = fs::read(f.job("registering")).unwrap();
    fs::remove_file(f.job("registering")).unwrap();
    fs::write(
        f.native("metadata"),
        r#"{"type":"DocumentType","parent":""}"#,
    )
    .unwrap();
    f.once();
    assert!(f.job("registered").exists());
    assert!(!f.private("metadata").exists());
    fs::write(f.job("registering"), intent).unwrap();
    f.once();
    assert_eq!(f.receipt()["sha256"], HASH);
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
}

#[test]
fn invalid_claim_does_not_strand_a_pre_upgrade_pending_file() {
    let f = Fixture::new();
    fs::create_dir(f.path("pending")).unwrap();
    fs::write(f.path("pending.fb2"), b"abc").unwrap();
    f.once();
    assert_eq!(fs::read_dir(f.path("rejected")).unwrap().count(), 1);
    assert!(!f.path("pending.fb2").exists());
    assert_eq!(fs::read(f.job("original.fb2")).unwrap(), b"abc");
}

#[test]
fn corrupt_active_state_does_not_wedge_the_inbox_on_duplicate() {
    let f = Fixture::new();
    f.publish("first.fb2");
    f.once();
    fs::write(f.job("metadata.json"), b"{").unwrap();
    fs::write(f.job("error.txt"), b"truncated").unwrap();
    f.publish("again.fb2");
    f.submission("other", "Other.pdf", "local", "", b"%PDF-other");
    f.registrar("");
    f.once();
    assert!(!f.path("pending").exists());
    assert_eq!(fs::read_dir(f.path("rejected")).unwrap().count(), 1);
    assert_eq!(fs::read(f.job("original.fb2")).unwrap(), b"abc");
    assert_eq!(fs::read(f.job("error.txt")).unwrap(), b"truncated");
    assert_eq!(fs::read(f.native("pdf")).unwrap(), b"%PDF-other");
}
