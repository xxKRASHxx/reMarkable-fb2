"""Host-only tests. No emulator, saved machine or real library is used."""

import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid
import zipfile


SCRIPTS = Path(__file__).resolve().parent
STAGE = runpy.run_path(str(SCRIPTS / "device-files.py"))
BOOK = "1c8aea240cac775ae71e61ccf6c579730ef73b7898890793fef0d83e0dbb6f39"


class Scratch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.home = self.work / "home"
        self.source = self.work / "samples"
        self.source.mkdir()
        self.private = self.home / STAGE["PRIVATE"].relative_to("/")
        self.library = self.home / STAGE["LIBRARY"].relative_to("/")


class Staging(Scratch):
    def test_raw_fb2_is_koreader_only(self):
        (self.source / "Book.fb2").write_bytes(b"book")
        self.assertFalse(STAGE["populate"](self.source, self.home))
        self.assertFalse(list(self.library.iterdir()))
        entries = STAGE["populate"](self.source, self.work / "koreader", koreader=True)
        self.assertEqual(list(entries.values()), ["Book.fb2"])

    def test_preserve_path_and_seed_once(self):
        folder = self.source / "Books/Fiction"
        folder.mkdir(parents=True)
        (folder / "Автор.FB2").write_bytes(b"book")
        (folder / "link.fb2").symlink_to("Автор.FB2")
        (folder / ".hidden.fb2").write_bytes(b"hidden")
        staging = self.private / "staging"
        staging.mkdir(parents=True)
        seeded = set()
        STAGE["populate"](self.source, self.home, seeded=seeded)
        self.assertFalse(list(self.library.glob("*.fb2")))
        submission, = staging.iterdir()
        self.assertEqual((submission / "payload").read_bytes(), b"book")
        self.assertEqual(json.loads((submission / "metadata.json").read_text()), {
            "originalName": "Автор.FB2", "destination": "Books/Fiction", "source": "local"})
        self.assertEqual(seeded, {hashlib.sha256(b"book").hexdigest()})
        shutil.rmtree(submission)
        STAGE["stage_seed"](self.home, folder / "Автор.FB2", Path("Renamed.fb2"), seeded)
        self.assertEqual(list(staging.iterdir()), [])

    def test_invalid_sources_never_publish(self):
        staging = self.private / "staging"
        staging.mkdir(parents=True)
        path = self.source / "empty.fb2"
        path.touch()
        for size in (0, 64 * 1024 * 1024 + 1):
            os.truncate(path, size)
            with self.assertRaises(ValueError):
                STAGE["stage_seed"](self.home, path, Path(path.name), set())
        path.write_bytes(b"book")
        os.link(path, self.source / "linked.fb2")
        with self.assertRaises(ValueError):
            STAGE["stage_seed"](self.home, path, Path(path.name), set())
        self.assertEqual(list(staging.iterdir()), [])

    def test_stopped_disk_refresh_preserves_legacy_and_seed_history(self):
        tools = os.pathsep.join([os.environ["PATH"], "/opt/homebrew/opt/e2fsprogs/sbin",
                                 "/usr/local/opt/e2fsprogs/sbin"])
        debugfs = shutil.which("debugfs", path=tools)
        mkfs = shutil.which("mke2fs", path=tools)
        if not debugfs or not mkfs or not STAGE["native_available"]():
            self.skipTest("requires e2fsprogs and native assets")
        shutil.copy(STAGE["SOURCE"] / "SampleFB2.fb2", self.source)
        entries = STAGE["populate"](self.source, self.home, koreader=True)
        (self.home / ".device-files.json").write_text(json.dumps(entries))
        legacy, = self.library.glob("*.metadata")
        image = self.work / "scratch.img"
        subprocess.run([mkfs, "-q", "-F", "-t", "ext4", "-d", self.home, image, "64M"],
                       check=True)

        def read(path):
            return subprocess.check_output([debugfs, "-R", f"cat {path}", image],
                                           stderr=subprocess.DEVNULL)

        for index in range(2):
            stage = self.work / f"stage-{index}"
            stage.mkdir()
            self.assertEqual(STAGE["update_home"](stage, image, debugfs, True), index == 0)
            self.assertEqual(read(STAGE["LIBRARY"] / legacy.name), legacy.read_bytes())
            self.assertEqual(json.loads(read("/.device-files.json")), entries)
            self.assertIn(BOOK, json.loads(read("/.fb2-seeds.json")))


class LegacyRetirement(Scratch):
    """Only synthetic home partitions. Never open an emulator machine."""

    def setUp(self):
        super().setUp()
        tools = os.pathsep.join([os.environ["PATH"], "/opt/homebrew/opt/e2fsprogs/sbin",
                                 "/usr/local/opt/e2fsprogs/sbin"])
        self.debugfs = shutil.which("debugfs", path=tools)
        self.mkfs = shutil.which("mke2fs", path=tools)
        if not self.debugfs or not self.mkfs:
            self.skipTest("requires e2fsprogs")
        self.image = self.work / "scratch.img"
        self.sample = self.source / "SampleFB2.fb2"
        shutil.copyfile(STAGE["SOURCE"] / self.sample.name, self.sample)
        entries = STAGE["populate"](self.source, self.home, koreader=True)
        self.old, = entries
        self.assertEqual(self.old, "d44339ba-ac59-53d8-b46a-9a6752dd3a21")
        self.manifest = self.home / ".device-files.json"
        self.manifest.write_text(json.dumps(entries))
        self.legacy = self.library / f"{self.old}.metadata"
        self.seeds = self.home / ".fb2-seeds.json"
        self.seeds.write_text(json.dumps([BOOK]))
        self.archive = self.private / "library"
        self.archive.mkdir(parents=True)
        (self.private / "jobs").mkdir()
        self.uid = str(uuid.uuid4())
        self.receipt = self.archive / f"{self.uid}.metadata"
        self.receipt.write_text(json.dumps({
            "originalName": self.sample.name, "source": "demo", "sha256": BOOK,
            "originalFormat": "fb2", "targetFormat": "epub", "importedAt": "2026-12-16T12:00:00Z"}))
        self.original = self.receipt.with_suffix(".fb2")
        shutil.copyfile(self.sample, self.original)
        self.link = self.receipt.with_suffix(".epub")
        self.link.symlink_to(f"../../remarkable/xochitl/{self.uid}.epub")
        self.replacement = self.library / f"{self.uid}.epub"
        shutil.copyfile(STAGE["SOURCE"] / "SampleEPUB.epub", self.replacement)
        self.replacement.with_suffix(".metadata").write_text(
            '{"type":"DocumentType","parent":"","visibleName":"The Tide Post"}')
        self.replacement.with_suffix(".content").write_text('{"fileType":"epub"}')

    def build(self):
        self.image.unlink(missing_ok=True)
        subprocess.run([self.mkfs, "-q", "-F", "-t", "ext4", "-d", self.home, self.image, "16M"],
                       check=True)

    def inspect(self, command):
        return subprocess.check_output([self.debugfs, "-R", command, self.image],
                                       stderr=subprocess.DEVNULL)

    def read(self, path):
        return self.inspect(f"cat /{path.relative_to(self.home)}")

    def refresh(self, backup=None):
        # The installer itself is exercised separately. Keep these tests
        # independent of external binaries and any developer's local books.
        def prepare(home):
            (home / STAGE["PRIVATE"].relative_to("/") / "staging").mkdir(parents=True)

        update = STAGE["update_home"]
        with patch.dict(update.__globals__, SOURCE=self.source, stage_native=prepare):
            with tempfile.TemporaryDirectory(dir=self.work) as tmp:
                return update(Path(tmp), self.image, self.debugfs, True, backup=backup)

    def test_deferred_retirement_preserves_original_and_replacement(self):
        self.seeds.unlink()
        receipt = self.receipt.read_bytes()
        self.receipt.unlink()
        self.build()
        self.refresh(backup=lambda: self.fail("no receipt"))
        self.assertEqual(self.read(self.legacy), self.legacy.read_bytes())
        self.assertEqual(self.read(self.manifest), self.manifest.read_bytes())
        self.seeds.write_bytes(self.read(self.seeds))
        self.assertEqual(json.loads(self.seeds.read_text()), [BOOK])

        # Stand in for the boot that consumed staging and published its receipt.
        self.receipt.write_bytes(receipt)
        self.build()
        self.refresh()  # No backup capability: retirement must not run.
        self.assertEqual(self.read(self.legacy), self.legacy.read_bytes())
        stopped = self.work / "stopped-copy"
        shutil.copyfile(self.image, stopped)
        self.assertTrue(self.refresh(backup=lambda: STAGE["backup_for_retirement"](stopped)))
        backup, = self.work.glob("disk.before-fb2-retirement-*.qcow2")
        self.assertTrue(backup.samefile(stopped))
        expected = json.loads(self.legacy.read_bytes())
        expected["parent"] = "trash"
        self.assertEqual(json.loads(self.read(self.legacy)), expected)
        self.assertEqual(json.loads(self.read(self.manifest)), {})
        for path in [self.original, self.receipt, self.replacement, self.legacy.with_suffix(".fb2"),
                     self.legacy.with_suffix(".content"), self.seeds]:
            self.assertEqual(self.read(path), path.read_bytes())
        self.assertEqual(self.read(self.link), os.readlink(self.link).encode())
        self.assertFalse(self.refresh(backup=lambda: self.fail("already retired")))

    def test_failed_backup_leaves_legacy_and_manifest_intact(self):
        self.build()
        with self.assertRaises(OSError):
            self.refresh(backup=Mock(side_effect=OSError("no space for backup")))
        self.assertEqual(self.read(self.legacy), self.legacy.read_bytes())
        self.assertEqual(self.read(self.manifest), self.manifest.read_bytes())

    def test_unmanaged_or_wrong_path_never_retires(self):
        for manifest in [{}, {self.old: "Other/SampleFB2.fb2"}, {str(uuid.uuid4()): self.sample.name}]:
            with self.subTest(manifest=manifest):
                self.manifest.write_text(json.dumps(manifest))
                self.build()
                self.refresh(backup=lambda: self.fail("not a managed demo"))
                self.assertEqual(self.read(self.legacy), self.legacy.read_bytes())
                self.assertEqual(self.read(self.manifest), self.manifest.read_bytes())

    def test_deleted_demo_not_seeded_during_upgrade(self):
        self.seeds.unlink()
        shutil.rmtree(self.private)
        for deleted in ("trash", "absent"):
            with self.subTest(deleted=deleted):
                if deleted == "absent":
                    self.legacy.unlink()
                else:
                    self.legacy.write_text('{"parent":"trash","type":"DocumentType"}')
                self.build()
                self.refresh(backup=lambda: self.fail("already deleted"))
                self.assertNotIn(BOOK.encode(), self.inspect(f'ls -p {STAGE["PRIVATE"]}/staging'))
                self.assertEqual(json.loads(self.read(self.seeds)), [BOOK])
                self.assertEqual(self.read(self.manifest), self.manifest.read_bytes())

    def test_edited_or_annotated_old_entry_never_qualifies(self):
        for field, value in [("parent", self.uid), ("visibleName", "Mine"), ("pinned", True),
                             ("lastOpened", "123"), ("version", 2), ("deleted", True)]:
            with self.subTest(field=field):
                self.reject_change(self.legacy, {field: value})
        self.reject_change(self.legacy.with_suffix(".content"), {"fileType": "notebook"})
        self.reject_change(self.legacy.with_suffix(".fb2"), b"modified")
        self.reject_change(self.legacy.with_suffix(".pagedata"), b"pages")
        ink = self.library / self.old
        ink.mkdir()
        (ink / "page.rm").write_bytes(b"strokes")
        self.build()
        self.refresh(backup=lambda: self.fail("annotated"))
        self.assertEqual(self.read(self.legacy), self.legacy.read_bytes())
        self.assertEqual(self.read(ink / "page.rm"), b"strokes")

    def reject_change(self, path, value):
        old = path.read_bytes() if path.exists() else None
        try:
            if isinstance(value, dict):
                value = json.dumps(json.loads(old) | value).encode()
            path.write_bytes(value)
            self.build()
            self.assertIsNone(STAGE["verified_legacy_demo"](self.inspect), path)
        finally:
            if old is None:
                path.unlink()
            else:
                path.write_bytes(old)

    def test_incomplete_or_conflicting_replacement_never_qualifies(self):
        for field, value in [("sha256", "a" * 64), ("targetFormat", "pdf"),
                             ("source", None), ("importedAt", "invalid")]:
            with self.subTest(field=field):
                self.reject_change(self.receipt, {field: value})
        self.reject_change(self.receipt, b"{")
        self.reject_change(self.archive / f"{uuid.uuid4()}.metadata", self.receipt.read_bytes())
        self.reject_change(self.private / "jobs" / BOOK, b"unresolved")
        self.reject_change(self.original, b"different")
        self.reject_change(self.replacement, self.replacement.read_bytes()[:-20])
        # A valid ZIP with the same title and a different story is not sufficient.
        other = io.BytesIO()
        with zipfile.ZipFile(self.replacement) as src, zipfile.ZipFile(other, "w") as dst:
            for item in src.infolist():
                dst.writestr(item, src.read(item).replace(b"Nell", b"Else"))
        self.reject_change(self.replacement, other.getvalue())
        self.reject_change(self.replacement.with_suffix(".content"), {"fileType": "notebook"})
        self.reject_change(self.replacement.with_suffix(".metadata"), {"parent": "trash"})
        self.reject_change(self.replacement.with_suffix(".tombstone"), b"deleted")
        self.link.unlink()
        self.link.symlink_to("../../remarkable/xochitl/other.epub")
        self.build()
        self.assertIsNone(STAGE["verified_legacy_demo"](self.inspect))


@unittest.skipUnless(shutil.which("jq"), "requires host jq")
class Registrar(Scratch):
    def setUp(self):
        super().setUp()
        self.library.mkdir(parents=True)
        vellum = self.home / "root/.vellum"
        self.bin = vellum / "bin"
        self.bin.mkdir(parents=True)
        (self.bin / "jq").symlink_to(shutil.which("jq"))
        share = vellum / "share/remarkable-fb2"
        share.mkdir(parents=True)
        shutil.copy(SCRIPTS / "native-folder.jq", share)
        self.script = share / "native-register.sh"
        # Redirect only the test copy. No environment override in the real adapter.
        script = (SCRIPTS / "native-register.sh").read_text()
        # No host sync or access to real broker pipes, even on a test failure.
        script = script.replace("\n    sync\n", "\n    :\n").replace("/run/xovi-", str(self.work / "xovi-"))
        (self.work / "probe").write_text(f"{uuid.uuid4()}\n")
        self.script.write_text(script.replace("/home/root", str(self.home / "root"))
                               .replace("/proc/sys/kernel/random/uuid", str(self.work / "probe")))
        self.job = self.private / "jobs" / BOOK
        self.job.mkdir(parents=True)
        self.book = self.job / "book.epub"
        self.book.write_bytes(b"epub bytes")
        self.books = self.entry("Books", "")
        self.fiction = self.entry("Fiction", self.books)
        self.pin(self.fiction)
        self.id = self.entry("Book", self.fiction, "DocumentType")
        shutil.copyfile(self.book, self.library / f"{self.id}.epub")
        self.content = self.library / f"{self.id}.content"
        self.content.write_text('{"fileType":"epub"}')

    def pin(self, parent):
        digest = hashlib.sha256(self.book.read_bytes()).hexdigest()
        (self.job / "registering").write_text(f"{BOOK}\n{parent}\n{digest}\n")

    def fake_broker(self, body):
        for name in ("xovi-mb", "xovi-mb-out"):
            os.mkfifo(self.work / name)
        for name, code in {
            "systemctl": "echo 00000000000000000000000000000001",
            "journalctl": "echo '[librarian]: Library resolved'",
            "systemd-run": 'request=${!#}\necho "$request" >> calls\n' + body,
        }.items():
            path = self.bin / name
            path.write_text("#!/bin/bash\nset -eu\n" + code + "\n")
            path.chmod(0o755)

    def entry(self, name, parent, kind="CollectionType"):
        uid = str(uuid.uuid4())
        (self.library / f"{uid}.metadata").write_text(json.dumps({
            "visibleName": name, "parent": parent, "type": kind}))
        return uid

    def invoke(self, *args):
        return subprocess.run(["bash", self.script, *args], cwd=self.work,
                              env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}"},
                              capture_output=True, text=True, timeout=5)

    def register(self, destination, fmt="epub"):
        return self.invoke(self.book, BOOK, destination, "Book.fb2", fmt)

    def test_late_broker_probe_and_missing_folder_uuid(self):
        (self.library / f"{self.id}.epub").unlink()
        self.assertEqual(self.invoke("--ready").returncode, 75)
        self.assertEqual(self.register(self.fiction).returncode, 75)
        self.fake_broker('echo "${request#lookupEntry:}"')
        self.assertEqual(self.invoke("--ready").returncode, 0)
        self.assertEqual(self.register(str(uuid.uuid4())).returncode, 75)
        self.assertEqual(self.register("", "rmdoc").returncode, 75)
        self.assertFalse((self.job / ".librarian").exists())
        self.assertEqual((self.work / "calls").read_text(), "lookupEntry:" + (self.work / "probe").read_text())

    def test_restart_during_probe_requires_fresh_readiness(self):
        self.fake_broker('touch restarted; echo "${request#lookupEntry:}"')
        (self.bin / "systemctl").write_text(
            '#!/bin/bash\nif test -f restarted; then printf "%032d\\n" 2; else printf "%032d\\n" 1; fi\n')
        self.assertEqual(self.invoke("--ready").returncode, 75)
        self.assertEqual(self.invoke("--ready").returncode, 0)
        self.assertFalse((self.job / ".librarian").exists())

    def test_lost_broker_response_is_never_a_safe_retry(self):
        (self.library / f"{self.id}.epub").unlink()
        self.fake_broker("exit 75")
        for _ in range(2):
            self.assertNotIn(self.register("Books/Fiction").returncode, (0, 75))
        staged = self.job / ".librarian/Book.epub"
        self.assertEqual(staged.read_bytes(), self.book.read_bytes())
        self.assertEqual((self.work / "calls").read_text(),
                         f"importDocument:{staged},{self.fiction}\n")

    def test_missing_path_requires_verified_folder_before_import(self):
        (self.library / f"{self.id}.epub").unlink()
        self.pin("missing")
        self.fake_broker(f"echo {self.fiction}")
        self.assertNotIn(self.register("Books/Absent").returncode, (0, 75))
        self.assertEqual((self.work / "calls").read_text(), "ensureFolder:Books/Absent\n")

    def test_intent_must_match_the_retained_payload(self):
        self.book.write_bytes(b"changed")
        self.fake_broker("exit 1")
        self.assertNotIn(self.register(self.fiction).returncode, (0, 75))
        self.assertFalse((self.work / "calls").exists())

    def test_existing_unique_match_by_uuid_or_path(self):
        for destination in (self.fiction, "Books/Fiction"):
            result = self.register(destination)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), self.id)
        self.assertNotEqual(self.register("").returncode, 0)
        self.content.write_text('{"fileType":"notebook"}')
        self.assertNotEqual(self.register(self.fiction).returncode, 0)

    def test_ambiguous_or_trashed_ancestor(self):
        self.entry("Books", "")
        self.assertEqual(self.register("Books/Fiction").returncode, 75)
        (self.library / f"{self.books}.metadata").write_text(
            '{"type":"CollectionType","parent":"trash","visibleName":"Books"}')
        self.assertEqual(self.register(self.fiction).returncode, 75)

    def test_duplicate_bytes_and_invalid_paths(self):
        shutil.copyfile(self.book, self.library / f"{uuid.uuid4()}.epub")
        self.assertNotEqual(self.register(self.fiction).returncode, 0)
        for path in ("../X", "Books//X", "/Books", "x\ncommand", "bad:arg", "bad,folder"):
            self.assertEqual(self.register(path).returncode, 75)
        self.assertEqual(self.register("", "rmdoc").returncode, 75)

    def test_uncertain_request_never_replayed(self):
        (self.library / f"{self.id}.epub").unlink()
        (self.job / ".librarian").mkdir()
        result = self.register(self.fiction)
        self.assertNotIn(result.returncode, (0, 75))
        self.assertEqual(result.stdout, "")

    def test_replaced_parent_does_not_reach_broker(self):
        (self.library / f"{self.id}.epub").unlink()
        (self.library / f"{self.fiction}.metadata").unlink()
        self.entry("Fiction", self.books)
        result = self.register("Books/Fiction")
        self.assertNotIn(result.returncode, (0, 75))
        self.assertFalse((self.job / ".librarian").exists())


if __name__ == "__main__":
    unittest.main()
