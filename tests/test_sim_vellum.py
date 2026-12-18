"""Host-only staging, reboot and listing checks; no packages, network or emulator required."""

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from scripts.sim import files, smoke_vellum, web


BOOK = "84a4b46f-69cc-4b7e-aacd-bfe3b87bece5"
FOLDER = "dffcf136-7f25-469f-9506-2e91a9bfbdb2"
HARBOUR = "dd933a53-d590-4beb-a0f7-5ebccbfc6dbf"
OFFLINE = "91d7d478-efb3-4f40-a81c-9f37f0d19790"
FICTION = "dda9a360-1ed7-43f0-8d81-dacc84c02660"
DRIVE = "73f410da-283b-483d-9e23-4ec5263dbe45"
BEFORE = "34940e95-33cc-4190-a3cc-372c5a37d806"
AFTER = "4bc1ec82-a8f1-4bcb-b372-89515b11050d"
PROMPT = "\x1b[6nroot@remarkable-paper-pro:~# "
KERNEL = "Starting kernel ...\r\n"
COMMAND = b"exec bash /home/root/vellum-test/vellum-guest.sh"
REBOOT = f"VELLUM_REBOOT {BEFORE}\r\n"
RESUMED = f"VELLUM_RESUMED {AFTER}\r\n"
RECEIPT = f"Receipt: {BOOK}\r\n"
DRIVE_RECEIPT = f"Drive receipt: {DRIVE}\r\n"
PASSED = "Vellum lifecycle passed; native book and annotation unchanged\r\n"
READY = "WEB_READY\n"
LOG = RECEIPT + REBOOT + KERNEL + RESUMED + DRIVE_RECEIPT + PASSED + READY


class TemporaryGuest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        quiet = patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)


class Staging(TemporaryGuest):
    def setUp(self):
        super().setUp()
        self.home = self.work / "home"
        self.artifacts = self.work / "vellum-test"
        self.artifacts.mkdir()
        self.output = self.work / "staged"
        self.output.mkdir()
        for name in ("base.apk", "upgrade.apk", "vellum-dev.rsa"):
            (self.artifacts / name).write_text(name)
        self.public = self.artifacts / "vellum-dev.rsa.pub"
        self.public.write_text("-----BEGIN PUBLIC KEY-----\nVEVTVA==\n-----END PUBLIC KEY-----\n")
        self.candidate = self.work / "aarch64/remarkable-fb2-0.1.0_alpha-r0.apk"
        self.candidate.parent.mkdir()
        self.candidate.write_bytes((self.artifacts / "base.apk").read_bytes())
        self.key = self.work / self.public.name
        self.key.write_bytes(self.public.read_bytes())
        self.record = self.work / "package-build.txt"
        self.record.write_text("vbuild command\n" + "".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(self.work)}\n"
            for p in (self.candidate, self.key)))

    def stage(self):
        with patch.object(smoke_vellum, "fetch"):
            smoke_vellum.stage(self.home, self.artifacts)

    def test_stage_only_expected_inputs(self):
        (self.candidate.parent / "remarkable-fb2-old-r0.apk").write_text("stale")
        self.stage()
        test = self.home / "root/vellum-test"
        self.assertEqual({p.name for p in test.iterdir()}, {
            ".disposable", "vellum-guest.sh", "base.apk", "upgrade.apk", "vellum-dev.rsa.pub",
            "SampleFB2.fb2", "sample.sha256", "artifacts.sha256", "candidate",
        })
        self.assertEqual((test / "artifacts.sha256").read_text(), "".join(
            f"{hashlib.sha256((self.artifacts / name).read_bytes()).hexdigest()}  {name}\n"
            for name in ("base.apk", "upgrade.apk", self.public.name)))
        self.assertEqual((test / "sample.sha256").read_text().strip(), files.DEMO_SHA)
        self.assertFalse((self.home / "root/native").exists())
        self.assertFalse((self.home / "root/.local").exists())
        self.assertFalse((self.home / "root/.vellum").exists())

    def test_release_key_and_nonzero_revisions_from_build_record(self):
        candidate = self.candidate.with_name("remarkable-fb2-2.3.4_rc10-r9.apk")
        key = "vellum-release.rsa.pub"
        candidate.write_bytes(self.candidate.read_bytes())
        for path in (self.public, self.key):
            path.with_name(key).write_bytes(path.read_bytes())
        self.record.write_text(self.record.read_text().replace(self.candidate.name, candidate.name)
                               .replace(self.public.name, key))
        self.stage()
        test = self.home / "root/vellum-test"
        self.assertEqual((test / "candidate").read_text(),
                         f"remarkable-fb2-2.3.4_rc10-r9 remarkable-fb2-2.3.4_rc10-r10 {key}\n")
        self.assertTrue((test / "artifacts.sha256").read_text().endswith(f"  {key}\n"))
        self.assertFalse((test / self.public.name).exists())
        self.check_guest_inputs(test, valid=True)
        (test / "vellum-release.rsa").touch()
        self.check_guest_inputs(test, valid=False)

    def check_guest_inputs(self, test, *, valid):
        # Only the pre-bootstrap checks, in scratch storage. Never run system setup.
        script = (test / "vellum-guest.sh").read_text()
        program = ("set -euo pipefail\nkeys=$PWD/keys\n"
                   + script[script.index("absent()"):script.index("\noffline\n")]
                   + "\ncheck_inputs\n")
        result = subprocess.run(["bash", "-c", program], cwd=test, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, valid, result.stderr)

    def test_guest_rejects_truncated_manifest_and_linked_key(self):
        self.stage()
        test = self.home / "root/vellum-test"
        self.check_guest_inputs(test, valid=True)
        manifest = test / "artifacts.sha256"
        content = manifest.read_text()
        manifest.write_text(content.splitlines()[0] + "\n")
        self.check_guest_inputs(test, valid=False)
        manifest.write_text(content)
        key = test / self.key.name
        key.unlink()
        key.symlink_to(self.key)
        self.check_guest_inputs(test, valid=False)

    def test_reject_ambiguous_or_unsafe_key(self):
        original = self.record.read_text()
        for invalid in (original + "a" * 64 + "  vellum-release.rsa.pub\n",
                        original.replace(self.key.name, f"../{self.key.name}")):
            self.record.write_text(invalid)
            with self.assertRaisesRegex(ValueError, "public signing key"):
                smoke_vellum.stage_artifacts(self.output, self.artifacts)

    def test_require_recorded_upgrade_for_commit_builds(self):
        record = "SOURCE_COMMIT=" + "a" * 40 + "\n" + self.record.read_text()
        for suffix in ("", "b" * 64 + "  vellum-test/upgrade.apk\n"):
            self.record.write_text(record + suffix)
            with self.assertRaisesRegex(ValueError, "recorded build output"):
                smoke_vellum.stage_artifacts(self.output, self.artifacts)

    def test_reject_linked_artifact(self):
        self.public.unlink()
        self.public.symlink_to("vellum-dev.rsa")
        with self.assertRaisesRegex(ValueError, "regular test artifact"):
            self.stage()

    def test_never_stage_over_simulator_helpers(self):
        native = self.home / "root/native"
        native.mkdir(parents=True)
        (native / ".fb2-enabled").touch()
        with self.assertRaisesRegex(ValueError, "empty disposable home"):
            self.stage()
        self.assertFalse((self.home / "root/vellum-test").exists())

    def test_reject_non_public_key(self):
        self.public.write_text("wrong key type")
        with self.assertRaisesRegex(ValueError, "public signing key"):
            self.stage()

    def test_reject_replaced_candidate_or_key(self):
        for path in (self.artifacts / "base.apk", self.candidate, self.public, self.key):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(original.replace(b"VEVTVA", b"QUJDRA") + b"\n")
                with self.assertRaisesRegex(ValueError, "recorded build output"):
                    smoke_vellum.stage_artifacts(self.output, self.artifacts)
                path.write_bytes(original)

    def test_reject_stale_or_ambiguous_build_record(self):
        original = self.record.read_text()
        for invalid in (original * 2, original.replace("aarch64", "armv7"),
                        original.replace(self.key.name, "other.pub")):
            with self.subTest(record=invalid), self.assertRaises(ValueError):
                self.record.write_text(invalid)
                smoke_vellum.stage_artifacts(self.output, self.artifacts)

    def test_reject_linked_canonical_build(self):
        self.candidate.unlink()
        self.candidate.symlink_to(self.artifacts / "base.apk")
        with self.assertRaisesRegex(ValueError, "regular test artifact"):
            self.stage()

    def test_reject_base_as_upgrade(self):
        (self.artifacts / "upgrade.apk").write_bytes(self.candidate.read_bytes())
        with self.assertRaisesRegex(ValueError, "distinct upgrade"):
            self.stage()


class Overlay(TemporaryGuest):
    def run_helper(self, *args, errors):
        # Exercise the guest's retry policy without invoking host mount tools.
        guest = (smoke_vellum.GUEST / "vellum-guest.sh").read_text()
        helper = guest.split("<<'UMOUNT'\n", 1)[1].split("\nUMOUNT\n", 1)[0]
        helper = helper.replace("/usr/bin/umount", "./fake")
        fake = self.work / "fake"
        fake.write_text("""#!/bin/sh
echo "$*" >> calls
read -r status message < next || exit 1
sed -i.bak '1d' next
echo "$message" >&2
exit "$status"
""")
        fake.chmod(0o700)
        (self.work / "next").write_text("".join(f"{s} {m}\n" for s, m in errors))
        calls = self.work / "calls"
        calls.write_text("")
        result = subprocess.run(["sh", "-c", "sleep() { :; }\n" + helper, "umount", *args],
                                cwd=self.work, capture_output=True, text=True)
        return result.returncode, calls.read_text().splitlines()

    def test_only_transient_overlay_busy_is_retried(self):
        busy = "umount: /etc: target is busy."
        retry = [(32, busy), (0, "")]
        self.assertEqual(self.run_helper("-R", "/etc", errors=retry), (0, ["-R /etc"] * 2))
        self.assertEqual(self.run_helper("-R", "/etc", errors=[(32, busy)] * 6),
                         (32, ["-R /etc"] * 5))
        for status, message in [(1, busy), (32, "permission denied"), (32, "other: target is busy.")]:
            self.assertEqual(self.run_helper("-R", "/etc", errors=[(status, message)]),
                             (status, ["-R /etc"]))
        self.assertEqual(self.run_helper("-R", "/drive", errors=retry), (32, ["-R /drive"]))
        self.assertEqual(self.run_helper("/etc", errors=retry), (32, ["/etc"]))


class Console(TemporaryGuest):
    def setUp(self):
        super().setUp()
        (self.work / "serial").touch()

    def boot(self, *chunks, mode="vellum"):
        self.serial = Mock()
        self.serial.recv.side_effect = [c.encode() for c in chunks] + [b""]
        return web.boot(self.serial, self.work, Mock(), mode)

    def test_same_console_fragmented_prompts_and_markers(self):
        chunks = [KERNEL + PROMPT[:8], PROMPT[8:], "\r\n" + RECEIPT + REBOOT[:19],
                  REBOOT[19:] + PROMPT + "\r\nU-Boot\r\n" + KERNEL[:5], KERNEL[5:] + PROMPT,
                  "\r\n" + RESUMED[:-1], "\n" + DRIVE_RECEIPT + PASSED + "WEB_", "READY\n"]
        self.assertIs(self.boot(*chunks), False)
        self.serial.connect.assert_called_once_with(str(self.work / "serial"))
        self.assertEqual(self.serial.sendall.call_args_list, [
            call(COMMAND + b"\r"), call(COMMAND + b" resume\r")])
        self.serial.settimeout.assert_called_with(45)
        self.assertEqual((self.work / "console.log").read_bytes(), "".join(chunks).encode())
        self.assertEqual(smoke_vellum.receipts("".join(chunks)), (BOOK, DRIVE))

    def test_early_kernel_uptime_also_proves_a_fresh_boot(self):
        startup = "[    0.231771] driver warning\r\n[    0.232536] another warning\r\n"
        self.assertIs(self.boot(PROMPT, REBOOT, startup + PROMPT, RESUMED + READY), False)
        self.serial.sendall.assert_called_with(COMMAND + b" resume\r")

    def test_never_resume_from_stale_evidence(self):
        for invalid in (PROMPT, REBOOT + PROMPT, REBOOT + PROMPT + "\r\n" + KERNEL,
                        REBOOT + "[   90.1234] shutting down\r\n" + PROMPT,
                        "echo " + REBOOT + KERNEL + PROMPT, REBOOT * 2 + KERNEL + PROMPT,
                        REBOOT.replace(BEFORE, "bad") + KERNEL + PROMPT, RESUMED, READY):
            with self.subTest(invalid=invalid):
                with self.assertRaises(RuntimeError):
                    self.boot(KERNEL + PROMPT, invalid, RESUMED + READY)
                self.serial.sendall.assert_called_once_with(COMMAND + b"\r")

    def test_reject_stale_failed_or_unconfirmed_resume(self):
        for invalid in ("", RESUMED.replace(AFTER, BEFORE), RESUMED.replace(AFTER, "bad"),
                        "echo " + RESUMED, RESUMED * 2, "WEB_FAILED 2\n", REBOOT, KERNEL):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                self.boot(PROMPT, REBOOT + KERNEL + PROMPT, invalid + READY)

    def test_reject_simulator_startup_and_fb2_relay(self):
        for line in ("NATIVE_READY", "NATIVE_FAILED", "/home/root/native/native-register.sh",
                     "sim-register.sh", "native-fb2d.service", "WEB_READY FB2"):
            with self.subTest(line=line), self.assertRaises(RuntimeError):
                self.boot(PROMPT, REBOOT + KERNEL + PROMPT, RESUMED + line + "\r\n" + READY)

    def test_reboot_timeout_without_resending_input(self):
        self.serial = Mock()
        clock = Mock(return_value=0)

        def timeout(_):
            clock.return_value += 60
            raise TimeoutError

        chunks = iter([PROMPT.encode(), REBOOT.encode()])
        self.serial.recv.side_effect = lambda size: next(chunks, None) or timeout(size)
        with patch.object(web.time, "monotonic", clock), self.assertRaisesRegex(
                RuntimeError, "kernel startup"):
            web.boot(self.serial, self.work, Mock(), "vellum")
        self.serial.sendall.assert_called_once_with(COMMAND + b"\r")
        self.assertEqual(clock.return_value, 240)

    def test_other_modes_keep_one_shot_web_startup(self):
        for mode in ("stock", "native", "koreader"):
            with self.subTest(mode=mode):
                self.assertIs(self.boot(PROMPT, "NATIVE_READY\r\nWEB_READY FB2\n", mode=mode), True)
                self.serial.sendall.assert_called_once_with(f"exec bash /home/.sim-web.sh {mode}\r".encode())


class Listings(TemporaryGuest):
    def setUp(self):
        super().setUp()
        self.log = self.work / "console.log"
        self.log.write_bytes(LOG.encode())
        self.relay = Mock()
        self.stock = Mock(return_value=True)
        guard = patch.object(web, "stock_asset", self.stock)
        guard.start()
        self.addCleanup(guard.stop)
        self.docs = {}
        for uid, parent, name in ((OFFLINE, "", "Offline"), (FOLDER, "", "Vellum"),
                                  (HARBOUR, FOLDER, "Harbour"), (FICTION, OFFLINE, "Fiction"),
                                  (BOOK, HARBOUR, "SampleFB2"), (DRIVE, FICTION, "DriveBook")):
            doc = {"ID": uid, "Parent": parent, "VisibleName": name}
            if uid in (BOOK, DRIVE):
                doc.update(Type="DocumentType", fileType="epub")
            else:
                doc.update(Type="CollectionType")
            self.docs.setdefault(parent, []).append(doc)

        def exchange(request):
            parent = request.split()[1].decode().removeprefix("/documents/")
            return 200, {}, json.dumps(self.docs[parent])

        self.relay.exchange.side_effect = exchange

    def verify(self):
        smoke_vellum.verify(self.work, self.relay)

    def test_both_branches_only_once(self):
        self.verify()
        self.stock.assert_called_once_with(self.relay)
        self.assertEqual(self.relay.exchange.call_count, 5)

    def test_require_exact_phase_evidence_before_web(self):
        for marker in (RECEIPT, REBOOT, RESUMED, DRIVE_RECEIPT, PASSED, READY):
            for replacement in ("", marker * 2, "echo " + marker):
                with self.subTest(marker=marker, replacement=replacement), self.assertRaises(RuntimeError):
                    self.log.write_bytes(LOG.replace(marker, replacement).encode())
                    self.verify()
        for invalid in (LOG.replace(DRIVE, BOOK), LOG.replace(AFTER, BEFORE),
                        LOG.replace(BOOK, "invalid"), LOG.replace(READY, "WEB_READY FB2\n"),
                        DRIVE_RECEIPT + LOG.replace(DRIVE_RECEIPT, "")):
            with self.subTest(log=invalid), self.assertRaises(RuntimeError):
                self.log.write_bytes(invalid.encode())
                self.verify()
        self.stock.assert_not_called()
        self.relay.exchange.assert_not_called()

    def test_require_stock_asset(self):
        self.stock.return_value = None
        with self.assertRaisesRegex(RuntimeError, "Stock JavaScript"):
            self.verify()
        self.relay.exchange.assert_not_called()

    def test_reject_wrong_uuid_notebook_raw_or_misplaced_book(self):
        for parent in (HARBOUR, FICTION):
            for change in ({"ID": AFTER}, {"ID": "bad"}, {"Parent": ""}, {"VisibleName": "Other"},
                           {"fileType": "fb2"}, {"fileType": "notebook"}, {"Type": "CollectionType"}):
                with self.subTest(parent=parent, change=change), patch.dict(self.docs[parent][0], change):
                    with self.assertRaises(RuntimeError):
                        self.verify()

    def test_reject_extra_demo_duplicates_and_invalid_folders(self):
        for parent, entries in self.docs.items():
            for extra in (entries[0], dict(entries[0], ID=AFTER, VisibleName="Reference"),
                          dict(entries[0], ID=AFTER, VisibleName="Demo.fb2", fileType="notebook")):
                with self.subTest(parent=parent, extra=extra), self.assertRaises(RuntimeError):
                    entries.append(extra)
                    try:
                        self.verify()
                    finally:
                        entries.pop()
        for change in ({"ID": FOLDER}, {"VisibleName": "Vellum"}, {"fileType": "notebook"},
                       {"Parent": BOOK}, {"Type": "DocumentType"}):
            with patch.dict(self.docs[""][0], change), self.assertRaises(RuntimeError):
                self.verify()

    def test_reject_failed_listing(self):
        self.relay.exchange.side_effect = None
        self.relay.exchange.return_value = 503, {}, b"[]"
        with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
