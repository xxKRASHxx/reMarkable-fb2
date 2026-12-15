use std::fs::{self, File};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant, SystemTime};
use tempfile::TempDir;

const HASH: &str = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
const UUID: &str = "ab77edb7-204c-4698-8e51-4d5ecbb6a821";
const REFERENCE: &[u8] = include_bytes!("../../../device-files/SampleEPUB.epub");

struct Fixture(TempDir);

impl Fixture {
    fn new() -> Self {
        let f = Self(tempfile::tempdir().unwrap());
        fs::set_permissions(f.0.path(), fs::Permissions::from_mode(0o700)).unwrap();
        fs::create_dir(f.path("inbox")).unwrap();
        fs::create_dir(f.path("staging")).unwrap();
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
        cmd.current_dir(self.0.path())
            .args(["--root", ".", "--converter", "./converter"]);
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
    f.script(
        "register",
        &format!(
            r#"
        test "$1" = "$PWD/jobs/{HASH}/book.epub"
        test "$2" = "{HASH}"
        test -f "jobs/$2/registering"
        echo import >> calls
        cp "$1" native
        echo {UUID}
    "#
        ),
    );
    f.once();
    assert_eq!(
        fs::read_to_string(f.job("imported.uuid")).unwrap().trim(),
        UUID
    );
    fs::write(f.path("native"), b"annotated").unwrap();
    f.publish("again.fb2");
    f.once();
    assert_eq!(fs::read(f.path("native")).unwrap(), b"annotated");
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
    fs::write(f.job("imported.uuid"), UUID).unwrap();
    fs::remove_file(f.job("registering")).unwrap();
    f.once();
    assert_eq!(fs::read_to_string(f.path("calls")).unwrap(), "import\n");
}

#[test]
fn only_explicit_negative_acknowledgement_allows_retry() {
    let f = Fixture::new();
    f.script("register", "echo absent >> calls; exit 75");
    f.publish("input.fb2");
    f.once();
    assert!(!f.job("registering").exists());
    f.script("register", &format!("echo import >> calls; echo {UUID}"));
    f.retry();
    assert_eq!(
        fs::read_to_string(f.path("calls")).unwrap(),
        "absent\nimport\n"
    );
    assert!(f.job("imported.uuid").exists());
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
        symlink(executable, f.path("fb2-converter")).unwrap();
    } else {
        f.script("fb2-converter", r#"cp reference.epub "$2""#);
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
