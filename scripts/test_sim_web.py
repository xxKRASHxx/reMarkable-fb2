"""Run with python3 -B scripts/test_sim_web.py. No browser or running tablet required."""

import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid


SCRIPTS = Path(__file__).resolve().parent
WEB = runpy.run_path(str(SCRIPTS / "sim-web.py"))
UUID = "12345678-aaaa-bbbb-cccc-0123456789ab"
FOLDER = "ffeeddcc-bbaa-9988-7766-554433221100"
ORIGIN = "http://127.0.0.1:8088"
SOURCE = b"\x00\xff\r\nFB2\nCONSOLE\n\x03\n"


def multipart(name="Book.Fb2", payload=SOURCE, mime="application/octet-stream"):
    return (f'--bound\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f'Content-Type: {mime}\r\n\r\n').encode() + payload + b"\r\n--bound--\r\n"


class Web(unittest.TestCase):
    def setUp(self):
        self.relay = Mock()
        self.relay.submit.return_value = (202, {}, b"queued")
        self.relay.exchange.return_value = (201, {}, b"stock")
        self.server = SimpleNamespace(origin=ORIGIN, relay=self.relay, overlay=(200, {}, b"script"))

    def post(self, body, dest=None, extra="", path="/upload", length=None):
        if dest is not None:
            extra += f"X-FB2-Destination: {dest}\r\n"
        raw = (f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:8088\r\nOrigin: {ORIGIN}\r\n"
               f"Content-Type: multipart/form-data; boundary=bound\r\n{extra}"
               f"Content-Length: {len(body) if length is None else length}\r\n\r\n")
        stream = Mock()
        stream.makefile.return_value = io.BytesIO(raw.encode() + body)
        with patch.object(WEB["Handler"], "log_message"):
            WEB["Handler"](stream, ("127.0.0.1", 8000), self.server)
        return int(stream.sendall.call_args_list[0].args[0].split()[1])

    def test_root_and_nested_destinations(self):
        for dest, expected in [("root", ""), (UUID, UUID)]:
            self.assertEqual(self.post(multipart("Книга.FB2"), dest), 202)
            self.relay.submit.assert_called_with("Книга.FB2", expected, SOURCE)
        self.relay.exchange.assert_not_called()

    def test_native_bytes_unchanged(self):
        self.server.overlay = None
        for ext in ["PDF", "epub", "rmdoc"]:
            body = multipart("Book." + ext)
            self.assertEqual(self.post(body), 201)
            self.assertEqual(self.relay.exchange.call_args.args[0].split(b"\r\n\r\n", 1)[1], body)
        self.relay.submit.assert_not_called()

    def test_never_fall_back(self):
        for dest in [None, "", "trash", UUID.upper(), "../books", "-" * 36]:
            self.assertEqual(self.post(multipart(), dest), 400)
        self.assertEqual(self.post(multipart("book.epub"), UUID), 400)
        self.server.overlay = None
        self.assertEqual(self.post(multipart(), UUID), 503)
        self.assertEqual(self.post(multipart()), 503)
        self.assertEqual(self.relay.mock_calls, [])

    def test_fail_closed(self):
        body = multipart()
        for bad in [
            multipart(""), multipart(".fb2"), multipart("../b.fb2"), multipart("a\\b.fb2"),
            multipart("a%2Fb.fb2"), multipart("a\r\nb.fb2"), multipart("a\x00b.fb2"),
            multipart("a" * 252 + ".fb2"), multipart("book.fb2.zip"), multipart("bookfb2"),
            multipart(payload=b""), multipart(mime="application/pdf"), multipart(mime="text/html"),
            multipart("a.epub", mime="application/x-fictionbook+xml"), body + body, body[:-5],
            body.replace(b'name="file"', b'name="other"'), body.replace(b'filename=', b'filename*='),
            multipart("a.epub")[:-11] + body,
        ]:
            with self.subTest(body=bad[:150]):
                self.assertEqual(self.post(bad), 400)
        for extra, status in [
            ("Host: example.net", 403), ("Origin: null", 403), ("Sec-Fetch-Site: cross-site", 403),
            ("X-FB2-Destination: root", 400), ("Content-Length: 1", 400),
            ("Content-Type: text/html", 400), ("Transfer-Encoding: chunked", 400),
        ]:
            self.assertEqual(self.post(body, UUID, extra + "\r\n"), status)
        self.assertEqual(self.post(body, UUID, length=len(body) + 1), 400)
        self.assertEqual(self.post(body, UUID, length=WEB["MAX_UPLOAD"] + 1), 413)
        self.assertEqual(self.post(body, UUID, path="/upload/fb2"), 404)
        self.assertEqual(self.relay.mock_calls, [])

    def test_overlay_requires_exact_digest_and_one_hook(self):
        overlay = WEB["web_overlay"]
        stock = WEB["IMPORT_HOOK"]
        self.relay.exchange.return_value = (200, {}, stock)
        self.assertIsNone(overlay(self.relay))
        with patch.dict(overlay.__globals__, STOCK_JS=hashlib.sha256(stock).hexdigest()):
            self.assertIn(b"useWebImport", overlay(self.relay)[2])
        self.relay.exchange.return_value = (200, {}, stock * 2)
        with patch.dict(overlay.__globals__, STOCK_JS=hashlib.sha256(stock * 2).hexdigest()):
            self.assertIsNone(overlay(self.relay))

    @unittest.skipUnless(shutil.which("node"), "JS callback test needs Node")
    def test_mixed_picker_and_drop(self):
        subprocess.run(["node", SCRIPTS / "test_web_import.js"], check=True)

    def test_bad_reply_disables_replay(self):
        serial = Mock()
        serial.makefile.return_value = io.BytesIO(b"SEND\nHTTP 5 " + b"0" * 64 + b"\nlost")
        relay = WEB["Relay"](serial)
        for _ in range(2):
            with self.assertRaises(OSError):
                relay.submit("Book.fb2", "", SOURCE)
        self.assertEqual(serial.sendall.call_count, 2)

    def test_wrong_receipt_is_not_success(self):
        relay = WEB["Relay"](Mock())
        for invalid in [b"not JSON", b'{"sha256":"unrelated"}',
                        json.dumps({"sha256": hashlib.sha256(SOURCE).hexdigest(),
                                    "originalFormat": "epub", "targetFormat": "epub"}).encode()]:
            relay.exchange = Mock(return_value=(201, {"X-FB2-UUID": UUID}, invalid))
            with self.assertRaises(OSError):
                relay.submit("Book.fb2", UUID, SOURCE)
            relay.exchange.assert_called_once()


class Guest(unittest.TestCase):
    """Run the Bash inbox functions and binary frame loop on an isolated socketpair."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "remarkable-fb2"
        self.root.mkdir()
        for directory in ("inbox", "staging", "library", "jobs"):
            (self.root / directory).mkdir()
        (self.root / "ready").touch()
        (self.root / "id").write_text(UUID)
        self.digest = hashlib.sha256(SOURCE).hexdigest()
        self.job = self.root / "jobs" / self.digest
        self.receipt = self.root / "library" / (UUID + ".metadata")
        self.original = self.receipt.with_suffix(".fb2")
        self.link = self.receipt.with_suffix(".epub")
        self.native = self.root.parent / "remarkable/xochitl"
        self.native.mkdir(parents=True)
        self.epub = self.native / (UUID + ".epub")

    def archive(self):
        self.receipt.write_text(json.dumps({
            "sha256": self.digest, "originalFormat": "fb2", "targetFormat": "epub",
            "originalName": "private.fb2", "source": "local", "importedAt": "2026-12-16T09:10:11Z",
        }))
        self.original.write_bytes(SOURCE)
        self.link.symlink_to("../../remarkable/xochitl/" + self.epub.name)
        shutil.copyfile(SCRIPTS.parent / "device-files/SampleEPUB.epub", self.epub)
        self.epub.with_suffix(".content").write_text('{"fileType":"epub"}')
        self.document()
        self.folder()

    def document(self, parent=FOLDER, **extra):
        self.epub.with_suffix(".metadata").write_text(json.dumps({
            "type": "DocumentType", "visibleName": "Renamed", "parent": parent, **extra,
        }))

    def folder(self, parent="", **extra):
        (self.native / (FOLDER + ".metadata")).write_text(json.dumps({
            "type": "CollectionType", "visibleName": "Книги", "parent": parent, **extra,
        }))

    def submit_again(self, relay):
        (self.root / "id").write_text(str(uuid.uuid4()))
        status, _, data = relay.submit("different-name.fb2", "", SOURCE)
        return status, json.loads(data)

    def guest(self):
        script = (SCRIPTS / "web-guest.sh").read_text()
        # Never execute boot, stty or system setup. Substitute only guest-specific
        # paths, Linux stat flags and delays/global sync for this desktop test.
        functions = script[script.index("fb2_ready()"):script.index("# Charger ADC")]
        loop = script[script.index("if fb2_ready; then echo"):]
        program = ("set -eu; umask 077; fb2_root=$PWD; sync() { :; }; sleep() { :; }\n"
                   + functions + loop).replace("/run/fb2-ready", "ready").replace(
                       "/proc/sys/kernel/random/uuid", "id")
        program = program.replace("/home/root/native/jq", "jq")
        if sys.platform == "darwin":
            program = program.replace("stat -c %h", "stat -f %l").replace("stat -c", "stat -f")
        host, guest = socket.socketpair()
        host.settimeout(5)
        with guest:
            process = subprocess.Popen(["bash", "-c", program], cwd=self.root, stdin=guest, stdout=guest)
        self.addCleanup(process.wait, timeout=5)
        self.addCleanup(host.close)
        relay = WEB["Relay"](host)
        self.addCleanup(relay.stream.close)
        return relay

    def test_private_binary_transfer(self):
        relay = self.guest()
        self.assertEqual(relay.stream.readline(), b"WEB_READY FB2\n")
        name = "Книга $(touch oops).fb2"
        status, _, result = relay.submit(name, UUID, SOURCE)
        self.assertEqual((status, json.loads(result)), (202, {"status": "queued"}))
        target = self.root / "inbox" / UUID
        self.assertFalse((self.root / "oops").exists())
        self.assertFalse(list((self.root / "staging").iterdir()))
        self.assertEqual((target / "payload").read_bytes(), SOURCE)
        self.assertEqual((target / "payload").stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads((target / "metadata.json").read_text()),
                         {"originalName": name, "destination": UUID, "source": "web"})
        self.assertEqual(relay.submit("other.fb2", "", b"new")[0], 503)
        self.assertEqual((target / "payload").read_bytes(), SOURCE)

    def test_receipt_and_active_states(self):
        relay = self.guest()
        self.assertEqual(relay.stream.readline(), b"WEB_READY FB2\n")
        self.job.mkdir()
        (self.job / "error.txt").touch()
        self.assertEqual(relay.submit("b.fb2", "", SOURCE)[0], 422)
        (self.job / "registering").touch()
        self.assertEqual(self.submit_again(relay), (202, {"status": "uncertain"}))
        self.archive()
        self.assertEqual(self.submit_again(relay), (202, {"status": "uncertain"}))
        shutil.rmtree(self.job)
        self.assertEqual(self.submit_again(relay), (201, {"status": "verified", "uuid": UUID,
                                                         "location": "My files/Книги/Renamed"}))

    def test_archived_original_required_and_untouched(self):
        self.archive()
        relay = self.guest()
        self.assertEqual(relay.stream.readline(), b"WEB_READY FB2\n")
        self.original.write_bytes(b"damaged")
        self.assertEqual(self.submit_again(relay), (202, {"status": "uncertain"}))
        self.assertEqual(self.original.read_bytes(), b"damaged")
        self.original.unlink()
        self.assertEqual(self.submit_again(relay), (202, {"status": "uncertain"}))
        target = self.root / "other"
        target.write_bytes(SOURCE)
        self.original.symlink_to(target)
        self.assertEqual(self.submit_again(relay), (202, {"status": "uncertain"}))
        self.assertTrue(self.original.is_symlink())
        self.assertEqual(target.read_bytes(), SOURCE)

    def test_broken_and_ambiguous_native_evidence(self):
        self.archive()
        relay = self.guest()
        self.assertEqual(relay.stream.readline(), b"WEB_READY FB2\n")
        uncertain = (202, {"status": "uncertain"})
        duplicate = self.native / (FOLDER + ".epub")
        shutil.copyfile(self.epub, duplicate)
        self.assertEqual(self.submit_again(relay), uncertain)
        duplicate.unlink()
        self.folder(parent=FOLDER)
        self.assertEqual(self.submit_again(relay), uncertain)
        self.folder()
        self.epub.with_suffix(".content").write_text('{"fileType":"notebook"}')
        self.assertEqual(self.submit_again(relay), uncertain)
        self.epub.with_suffix(".content").write_text('{"fileType":"epub"}')
        self.link.unlink()
        self.link.symlink_to(duplicate)
        self.assertEqual(self.submit_again(relay), uncertain)
        self.link.unlink()
        self.link.symlink_to("../../remarkable/xochitl/" + self.epub.name)
        self.epub.write_bytes(b"not an epub")
        self.assertEqual(self.submit_again(relay), uncertain)

    def test_duplicate_receipts_and_invalid_schema(self):
        self.archive()
        relay = self.guest()
        self.assertEqual(relay.stream.readline(), b"WEB_READY FB2\n")
        other = self.receipt.with_name(FOLDER + ".metadata")
        shutil.copyfile(self.receipt, other)
        self.assertEqual(self.submit_again(relay), (202, {"status": "uncertain"}))
        other.unlink()
        self.receipt.write_text(json.dumps({"sha256": self.digest, "originalFormat": "fb2",
                                            "targetFormat": "epub"}))
        self.assertEqual(self.submit_again(relay), (202, {"status": "uncertain"}))

    def test_report_current_location_and_trash(self):
        self.archive()
        relay = self.guest()
        self.assertEqual(relay.stream.readline(), b"WEB_READY FB2\n")
        self.folder(parent="trash")
        self.assertEqual(self.submit_again(relay), (409, {"status": "trash", "uuid": UUID,
                                                         "location": "Trash/Книги/Renamed"}))
        self.document(parent="", deleted=True)
        self.assertEqual(self.submit_again(relay), (409, {"status": "trash", "uuid": UUID,
                                                         "location": "Trash/Renamed"}))
        self.document(parent="", visibleName="Restored")
        self.assertEqual(self.submit_again(relay), (201, {"status": "verified", "uuid": UUID,
                                                         "location": "My files/Restored"}))

    def test_missing_marker_and_symlink(self):
        (self.root / "ready").unlink()
        relay = self.guest()
        self.assertEqual(relay.stream.readline(), b"WEB_READY\n")
        self.assertEqual(relay.submit("b.fb2", "", SOURCE)[0], 503)
        (self.root / "ready").touch()
        (self.root / "staging").rmdir()
        os.symlink("library", self.root / "staging")
        self.assertEqual(relay.submit("b.fb2", "", SOURCE)[0], 503)
        self.assertFalse(list((self.root / "inbox").iterdir()))

    def test_corrupt_transfer_never_published(self):
        relay = self.guest()
        self.assertEqual(relay.stream.readline(), b"WEB_READY FB2\n")
        relay.serial.sendall(b"3 " + b"0" * 64 + b" FB2\n")
        self.assertEqual(relay.stream.readline(), b"SEND\n")
        relay.serial.sendall(b"bad")
        self.assertIn(b"Checksum mismatch", relay.stream.readline())
        self.assertFalse(list((self.root / "inbox").iterdir()))


if __name__ == "__main__":
    unittest.main()
