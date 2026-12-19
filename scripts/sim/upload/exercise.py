"""Run inside the network-disabled ARM64 container, with no firmware mounted."""

import base64
from contextlib import closing, contextmanager
import hashlib
from http.client import HTTPResponse
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import unittest
from xml.etree import ElementTree
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session import Session, accepted


FOLDER = "12345678-1234-abcd-89ab-123456789abc"
BOOKS = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
JOBS = Path("/scratch/jobs")
ACTIVE = JOBS / "active"
SAMPLE = Path("/sample.fb2").read_bytes()
LIB = os.environ["TARGET_LIB"]
COMMAND = [LIB + "/ld-linux-aarch64.so.1", "--library-path",
           "/tmp/install/usr/lib:/tmp/build/QtWebApp:" + LIB, "/tmp/upload"]


def request(name="Book.fb2", data=SAMPLE, mime="application/octet-stream", dest="root", extra=b""):
    part = (f'--Fixture\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f'Content-Type: {mime}\r\n\r\n').encode() + data + b"\r\n"
    body = part + extra + b"--Fixture--\r\n"
    folder = "" if dest is None else f"X-FB2-Destination: {dest}\r\n"
    return (f"POST /upload HTTP/1.1\r\nHost: localhost\r\n{folder}Connection: close\r\n"
            f"Content-Type: multipart/form-data; boundary=Fixture\r\n"
            f"Content-Length: {len(body)}\r\n\r\n").encode() + body


@contextmanager
def connection(mode=""):
    # Only the connected socket crosses exec. Close the listener before the
    # adapter runs; there is no route from outside this network namespace.
    client, server = accepted()
    with client:
        with server:
            fd = server.fileno()
            process = subprocess.Popen([*COMMAND, str(fd), mode], pass_fds=(fd,), stdout=subprocess.PIPE)
        try:
            yield process, client
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()


def wait_for_child():
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        try:
            return int((ACTIVE / "converted.pid").read_text())
        except (FileNotFoundError, ValueError):
            time.sleep(0.01)
    raise AssertionError("Converter didn't start")


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if platform.machine() != "aarch64":
            raise RuntimeError("Expected Linux ARM64")
        os.umask(0o077)
        JOBS.mkdir(mode=0o700, exist_ok=True)
        for path in ("/tmp/upload", "/tools/fb2-convert", "/tools/check-epub"):
            with open(path, "rb") as binary:
                if binary.read(20)[18:] != b"\xb7\0":
                    raise RuntimeError(f"Not ARM64: {path}")

    def check_cleanup(self):
        self.assertEqual(list(JOBS.iterdir()), [])

    def tearDown(self):
        self.check_cleanup()

    def verify(self, status, receipt, calls, mode=""):
        if status != 201:
            self.assertEqual(calls, b"call\n" if mode == "refuse" else b"")
            self.assertEqual(receipt, {})
            return status, receipt, b""
        self.assertTrue(calls.startswith(b"call\n"))
        payload = calls[5:]
        self.assertEqual(len(payload), receipt["length"])
        self.assertEqual(hashlib.sha256(payload).hexdigest(), receipt["sha256"])
        return status, receipt, payload

    def check_book(self, data):
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            self.assertIsNone(book.testzip())
            self.assertEqual(book.read("mimetype"), b"application/epub+zip")
            container = ElementTree.fromstring(book.read("META-INF/container.xml"))
            package = container.find(".//{*}rootfile").attrib["full-path"]
            opf = ElementTree.fromstring(book.read(package))
            self.assertTrue(opf.findall(".//{*}spine/{*}itemref"))
            self.assertIn(b"The Tide Post", book.read(package))
            self.assertTrue(any(b"smallest post office" in book.read(n)
                                for n in book.namelist() if n.endswith(("html", "htm"))))


class Upload(Checks):
    def send(self, wire, status, mode=""):
        with connection(mode) as (process, client):
            client.sendall(wire)
            calls, _ = process.communicate(timeout=8)
            self.assertEqual(process.returncode, 0)
            with HTTPResponse(client) as response:
                response.begin()
                self.assertEqual(response.status, status)
                _, receipt, payload = self.verify(status, json.loads(response.read()), calls, mode)
                return receipt, payload

    def test_real_conversion_and_epub_passthrough(self):
        for dest in ("root", FOLDER):
            with self.subTest(dest=dest):
                result, data = self.send(request("Море.1.Fb2", dest=dest), 201)
                self.assertEqual(result["source"], hashlib.sha256(SAMPLE).hexdigest())
                self.assertEqual(result["destination"], dest)
                self.assertEqual(result["name"], "Море.1.epub")
                self.assertEqual(result["type"], "application/epub+zip")
                self.check_book(data)
                print("Recorded:", result, flush=True)
                self.native("Same.EPUB", result["type"], data)

    def native(self, name, mime, data):
        # The failing converter would expose an accidental conversion.
        result, received = self.send(request(name, data, mime, None), 201, "fail")
        self.assertEqual((result["name"], result["type"], received), (name, mime, data))

    def test_native_passthrough(self):
        self.native("Doc.pdf", "application/pdf", b"%PDF-1.7\n\x00\xff\n%%EOF\n")
        self.native("Note.rmdoc", "application/octet-stream", b"RMDOC\r\n\x00\xff")

    def test_maximum_input_and_name(self):
        stem = "я" * 118
        padded = SAMPLE.ljust(1024 * 1024, b" ")
        result, _ = self.send(request(stem + ".fb2", padded), 201)
        self.assertEqual(result["source"], hashlib.sha256(padded).hexdigest())
        self.assertEqual(result["name"], stem + ".epub")

    def test_rejections_never_reach_recorder(self):
        for wire, status in [
            (request(data=b"<FictionBook>"), 422), (request(data=b""), 400),
            (request(dest=None), 400), (request(dest=FOLDER.upper()), 400),
            (request(dest="root\r\nX-FB2-Destination: root"), 400),
            (request("../bad.fb2"), 400), (request("bad.fb2.zip"), 415),
            (request("x%2Fz.fb2"), 400), (request(".. .fb2"), 400), (request("x:y.fb2"), 400),
            (request("я" * 118 + "x.fb2"), 400),
            (request().replace(b"POST /upload", b"POST /other"), 400),
            (request().replace(b"POST /upload", b"GET /upload"), 400),
            (request().replace(b'name="file"', b'name="oops"'), 400),
            (request().replace(b"--Fixture--", b"--Missing--"), 400),
            (request(extra=b'--Fixture\r\nContent-Disposition: form-data; name="other"\r\n\r\nx\r\n'), 400),
            (request(data=b"x" * (1024 * 1024 + 1)), 413),
        ]:
            with self.subTest(status=status, prefix=wire[:100]):
                self.send(wire, status)

    def test_stalled_upload(self):
        self.send(request()[:-100], 408)

    def test_converter_failures_and_consumer_refusal(self):
        for mode in ("fail", "invalid", "bad-spine", "oversize", "stall", "refuse"):
            with self.subTest(mode=mode):
                self.send(request(), {"stall": 504, "refuse": 409}.get(mode, 422), mode)
                self.assertFalse(ACTIVE.exists())

    def test_low_space(self):
        filler = JOBS.parent / "filler"
        try:
            with filler.open("xb") as f:
                os.posix_fallocate(f.fileno(), 0, shutil.disk_usage(JOBS).free - 2 * 1024 * 1024)
            self.send(request(), 507)
        finally:
            filler.unlink(missing_ok=True)

    def test_busy_and_disconnect(self):
        with connection("stall") as (process, client):
            client.sendall(request())
            wait_for_child()
            self.send(request(data=b"x"), 503)
            client.close()
            self.assertEqual(process.communicate(timeout=2)[0], b"")
            self.assertEqual(process.returncode, 0)

    def test_abrupt_stop_and_recovery(self):
        archive = JOBS.parent / "untouched.epub"
        archive.write_bytes(b"existing")
        with connection("stall") as (process, client):
            client.sendall(request())
            pid = wait_for_child()
            process.kill()
            self.assertEqual(process.communicate(timeout=2)[0], b"")
        self.assertTrue((ACTIVE / "converted.epub").is_file())
        self.send(request(), 201)
        state = Path(f"/proc/{pid}/stat")
        if state.exists():
            self.assertEqual(state.read_text().split()[2], "Z")
        self.assertEqual(archive.read_bytes(), b"existing")
        archive.unlink()


def listing(folder=""):
    return f"GET /documents/{folder} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()


class Transactions(Checks):
    def setUp(self):
        self.app = Session(COMMAND)
        self.addCleanup(self.check_cleanup)
        self.addCleanup(self.app.close)
        self.assertEqual(self.app.control_op()["calls"], 0)

    def tearDown(self):
        self.assertEqual(list(ACTIVE.iterdir()), [])

    def no_handoff(self, status, reply):
        self.assertEqual(reply, (status, {}, b""))

    def recorded(self, reply, parent, name, native=None):
        status, receipt, data = self.verify(*reply)
        self.assertEqual(status, 201)
        self.assertEqual((receipt["destination"], receipt["name"]), (parent, name))
        if native is None:
            self.assertEqual(receipt["type"], "application/epub+zip")
            self.assertEqual(receipt["source"], hashlib.sha256(SAMPLE).hexdigest())
            self.check_book(data)
        else:
            self.assertEqual(data, native)
        return {"name": name, "parent": parent, "sha256": hashlib.sha256(data).hexdigest(),
                "length": len(data)}

    def ledger(self, *expected):
        snapshot = self.app.control_op()
        self.assertEqual(snapshot["calls"], len(expected))
        self.assertEqual(snapshot["records"], list(expected))
        return snapshot["listing"]

    def test_split_nested_upload_survives_navigation_prefetch_and_another_upload(self):
        wire = request("Nested.fb2", dest=FOLDER)
        with self.app.start(wire[:-500], "headers") as nested:
            self.no_handoff(200, self.app.exchange(listing()))
            self.no_handoff(200, self.app.exchange(listing(BOOKS)))
            root = self.recorded(self.app.exchange(request()), "root", "Book.epub")
            self.assertEqual(self.ledger(root), BOOKS)
            nested.client.sendall(wire[-500:])
            nested.resume()
            book = self.recorded(nested.finish(), FOLDER, "Nested.epub")
        self.ledger(root, book)

    def test_two_converted_books_wait_independently_and_third_is_busy(self):
        with self.app.start(request("First.fb2"), "before") as first:
            with self.app.start(request("Other.fb2", dest=FOLDER), "before") as other:
                self.assertEqual(len(list(ACTIVE.iterdir())), 2)
                self.no_handoff(503, self.app.exchange(request(data=b"x")))
                self.ledger()
                other.resume()
                second = self.recorded(other.finish(), FOLDER, "Other.epub")
            first.resume()
            root = self.recorded(first.finish(), "root", "First.epub")
        self.ledger(second, root)

    def test_changed_parent_refuses_before_handoff(self):
        for mutation in ("move", "delete", "trash", "disable"):
            with self.subTest(mutation=mutation), self.app.start(request(dest=FOLDER), "before") as pending:
                self.app.control_op(mutation)
                pending.resume()
                self.no_handoff(409, pending.finish())
                self.ledger()
                self.app.control_op("restore")

    def test_stale_revision_and_failed_selection(self):
        self.app.control_op("delete")
        self.no_handoff(404, self.app.exchange(listing(FOLDER)))
        self.no_handoff(409, self.app.exchange(request(dest=FOLDER)))
        self.app.control_op("restore")
        with self.app.start(request(dest=FOLDER), "headers") as stale:
            self.app.control_op("delete")
            self.app.control_op("restore")
            stale.resume()
            self.no_handoff(409, stale.finish())
        self.ledger()

    def test_missing_atomic_capability_fails_closed_for_fb2_only(self):
        self.app.control_op("disable")
        for dest in ("root", FOLDER):
            self.no_handoff(409, self.app.exchange(request(dest=dest)))
        self.ledger()
        pdf = b"%PDF-1.7\n%%EOF"
        wire = request("Doc.pdf", pdf, "application/pdf", None)
        self.ledger(self.recorded(self.app.exchange(wire), "", "Doc.pdf", pdf))

    def test_late_listing_and_overlapping_native_never_set_fb2_parent(self):
        with self.app.start(listing(), "listing") as late:
            self.no_handoff(200, self.app.exchange(listing(FOLDER)))
            with self.app.start(request(dest=FOLDER), "before") as pending:
                late.resume()
                self.no_handoff(200, late.finish())
                self.assertEqual(self.ledger(), "root")
                native = b"RMDOC\x00\x01"
                wire = request("Note.rmdoc", native, dest=None)
                note = self.recorded(self.app.exchange(wire), "", "Note.rmdoc", native)
                pending.resume()
                book = self.recorded(pending.finish(), FOLDER, "Book.epub")
        self.ledger(note, book)

    def test_cancel_or_wait_timeout_before_commit(self):
        with self.app.start(request(), "before") as pending:
            pending.client.close()
            pending.resume()
            self.no_handoff(None, pending.finish())
        with self.app.start(request(), "before") as pending:
            self.no_handoff(504, pending.finish())
        self.ledger()

    def test_recording_limit_refuses_without_evicting_earlier_documents(self):
        expected = []
        for i in range(32):
            name = f"Doc{i}.pdf"
            wire = request(name, b"%PDF", "application/pdf", None)
            expected.append(self.recorded(self.app.exchange(wire), "", name, b"%PDF"))
        self.no_handoff(503, self.app.exchange(request()))
        self.ledger(*expected)

    def test_delayed_reply_uses_saved_record_not_request_files(self):
        with self.app.start(request(dest=FOLDER), "after") as delayed:
            self.assertEqual(list(ACTIVE.iterdir()), [])
            self.no_handoff(200, self.app.exchange(listing()))
            self.app.control_op("move")
            delayed.resume()
            record = self.recorded(delayed.finish(), FOLDER, "Book.epub")
        self.ledger(record)

    def test_lost_or_timed_out_reply_never_retries_or_relocates(self):
        expected = []
        for lost in (True, False):
            name = "Lost" if lost else "Timed"
            with self.app.start(request(name + ".fb2", dest=FOLDER), "after") as pending:
                if lost:
                    pending.client.close()
                    pending.resume()
                status, receipt, calls = pending.finish()
                self.assertEqual((status, receipt), (None if lost else 504, {}))
                self.assertTrue(calls.startswith(b"call\n"))
                self.check_book(calls[5:])
                expected.append({"name": name + ".epub", "parent": FOLDER, "length": len(calls) - 5,
                                 "sha256": hashlib.sha256(calls[5:]).hexdigest()})
                self.no_handoff(200, self.app.exchange(listing()))
                self.ledger(*expected)


def browser(app):
    # One complete request per stdin line. Never accept a fault mode or a
    # converter path from the client. Only return the actual status and receipt.
    check = Checks()
    expected = []
    print("ARM64_READY", flush=True)
    while line := sys.stdin.buffer.readline(2 * 1024 * 1024):
        if not line.endswith(b"\n"):
            raise ValueError("Oversized or incomplete browser request")
        wire = base64.b64decode(line[:-1], validate=True)
        status, receipt, data = check.verify(*app.exchange(wire))
        check.assertEqual(list(ACTIVE.iterdir()), [])
        if status == 201 and receipt["destination"]:
            check.assertEqual(receipt["source"], hashlib.sha256(SAMPLE).hexdigest())
            check.check_book(data)
        if status == 201:
            expected.append({"parent": receipt["destination"], "name": receipt["name"],
                             "length": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        snapshot = app.control_op()
        check.assertEqual(snapshot["calls"], len(expected))
        check.assertEqual(snapshot["records"], expected)
        print(json.dumps([status, receipt]), flush=True)


if __name__ == "__main__" and sys.argv[1:] == ["--browser"]:
    Checks.setUpClass()
    with closing(Session(COMMAND)) as app:
        app.control_op()
        browser(app)
    Checks().check_cleanup()
elif __name__ == "__main__":
    unittest.main(verbosity=2)
