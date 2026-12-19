"""Exercise web uploads on a fresh headless Paper Pro, then discard it."""

import argparse
from contextlib import closing
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from uuid import UUID

from . import GUEST, ROOT, SOURCE, emulator, files, web


BOOKS = files.identifier(Path("Books"))
FICTION = files.identifier(Path("Books/Fiction"))


class StockEvidence:
    def __init__(self, stream):
        self.stream = stream

    def line(self):
        data = self.stream.readline(65536)
        if not data.endswith(b"\n"):
            raise RuntimeError("Incomplete stock upload evidence")
        return data.decode().rstrip("\n")

    def record(self, label):
        name, _, value = self.line().partition(" ")
        if name != label:
            raise RuntimeError(f"Expected {label}, got {name} {value}")
        return files.metadata(value)

    def expect(self, expected):
        actual = self.line()
        if actual != expected:
            raise RuntimeError(f"Expected {expected}, got {actual}")


def verify_stock(stream, mode="control"):
    """Require the complete folder chain and evidence for the requested control."""
    evidence = StockEvidence(stream)
    record, expect = evidence.record, evidence.expect

    def single(label, **expected):
        entries = record(label)
        if (not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict)
                or not expected.items() <= entries[0].items()):
            raise RuntimeError(f"Unexpected {label} listing: {entries}")
        return entries[0]

    def empty(label):
        entries = record(label)
        if entries != []:
            raise RuntimeError(f"Expected empty Books/Fiction at {label}: {entries}")

    single("root", VisibleName="Books", Parent="", ID=BOOKS, Type="CollectionType")
    single("Books", VisibleName="Fiction", Parent=BOOKS, ID=FICTION, Type="CollectionType")
    empty("before")
    if mode in ("destinations", "serialized"):
        verify_destinations(evidence, mode)
        return
    if mode != "control":
        raise ValueError(f"Unknown stock control: {mode}")
    expect("SampleFB2.fb2 400")
    empty("rejected")
    print("Stock FB2: HTTP 400, no new document")
    digest, _, name = evidence.line().partition("  ")
    if not re.fullmatch("[a-f0-9]{64}", digest) or name != "Converted.epub":
        raise RuntimeError(f"Missing converter digest: {digest} {name}")
    empty("destination")
    expect("Converted.epub 201")
    book = single("imported", Parent=FICTION, Type="DocumentType", fileType="epub")
    uid = book.get("ID")
    if not isinstance(uid, str) or not re.fullmatch(web.FOLDER_ID, uid) or uid in (BOOKS, FICTION):
        raise RuntimeError(f"Invalid or reused book UUID: {uid}")
    metadata = record("metadata")
    if (metadata.get("parent") != FICTION or metadata.get("type") != "DocumentType"
            or metadata.get("deleted") or record("content").get("fileType") != "epub"):
        raise RuntimeError(f"Unexpected native EPUB metadata for {uid}: {metadata}")
    expect(f"{digest}  /home{files.LIBRARY}/{uid}.epub")
    expect("STOCK_DONE")
    print(f"Stock EPUB: HTTP 201, Books/Fiction ({FICTION}), UUID {uid}, SHA-256 {digest}")


def verify_destinations(evidence, mode):
    """Check the request order, then join listings to native books by UUID and hash."""
    listings = []
    uploads = {}
    completed = {}

    def listing(label, parent):
        entries = evidence.record(label)
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            raise RuntimeError(f"Invalid {label} listing: {entries}")
        listings.append((label, parent, completed.copy(), entries))

    def begin(fd, name, parent, *, tagged=False, other=None):
        listing(f"select:{fd}:{parent or 'root'}", parent)
        if other is not None:
            listing(f"other:{other or 'root'}", other)
        header = (parent or "root") if tagged else "-"
        event = evidence.line()
        match = re.fullmatch(rf"begin:{fd}:{header} ([a-f0-9]{{64}})  {name}\.epub", event)
        if not match or match[1] in uploads:
            raise RuntimeError(f"Missing or repeated {name} request: {event}")
        uploads[match[1]] = (name, parent, header)

    def finish(fd, name, status="201"):
        evidence.expect(f"finish:{fd}:{name}.epub {status}")
        completed[name] = "HTTP 201" if status == "201" else "response unknown"

    def pair(first, second, a, b):
        evidence.expect(f"capture:{first} {a or 'root'}")
        evidence.expect(f"capture:{second} {b or 'root'}")
        listing(f"stale:{b or 'root'}", b)
        begin(3, first, a)
        evidence.expect(f"blocked:{first} producer")
        evidence.expect(f"blocked:{first} prefetch")
        finish(3, first)
        begin(3, second, b)
        evidence.expect(f"blocked:{second} prefetch")
        finish(3, second)
        listing(f"prefetch:{a or 'root'}", a)

    if mode == "serialized":
        pair("FirstNested", "NextRoot", FICTION, "")
        pair("FirstRoot", "NextNested", "", FICTION)
        listing(f"select:3:{FICTION}", FICTION)
        evidence.expect("refuse:NoSelection selection")
        begin(3, "Lost", "")
        finish(3, "Lost", "unknown")
        evidence.expect("refuse:Queued uncertain")
    else:
        begin(3, "Nested", FICTION)
        finish(3, "Nested")
        begin(3, "Root", "", tagged=True)
        finish(3, "Root")
        begin(3, "NestedThenRoot", FICTION, tagged=True, other="")
        finish(3, "NestedThenRoot")
        begin(3, "RootThenNested", "", tagged=True, other=FICTION)
        finish(3, "RootThenNested")
        begin(3, "StockA", FICTION)
        begin(4, "StockB", "")
        finish(4, "StockB")
        finish(3, "StockA")
        begin(3, "TaggedA", "", tagged=True)
        begin(4, "NativeB", FICTION)
        finish(4, "NativeB")
        finish(3, "TaggedA")
    listing("final:root", "")
    listing("final:Books", BOOKS)
    listing("final:Fiction", FICTION)

    native = {}
    for _ in completed:
        event = evidence.line()
        match = re.fullmatch(rf"([a-f0-9]{{64}})  /home{files.LIBRARY}/({web.FOLDER_ID})\.epub", event)
        if not match or match[1] not in uploads or match[1] in native or match[2] in (BOOKS, FICTION):
            raise RuntimeError(f"Unmatched native EPUB: {event}")
        digest, uid = match.groups()
        metadata, content = evidence.record("metadata"), evidence.record("content")
        if (not isinstance(metadata, dict) or not isinstance(content, dict)
                or metadata.get("parent") not in ("", BOOKS, FICTION)
                or metadata.get("type") != "DocumentType" or metadata.get("deleted", False) is not False
                or content.get("fileType") != "epub" or any(uid == doc[0] for doc in native.values())):
            raise RuntimeError(f"Unexpected native EPUB metadata for {uid}: {metadata}")
        native[digest] = (uid, metadata["parent"])
    evidence.expect(f"{mode.upper()}_DONE")

    # Check all earlier snapshots too: a half-sent request must not be listed.
    for label, parent, finished, entries in listings:
        expected = {uid: ("DocumentType", "epub") for digest, (uid, folder) in native.items()
                    if folder == parent and uploads[digest][0] in finished}
        if parent in ("", BOOKS):
            expected[BOOKS if parent == "" else FICTION] = ("CollectionType", None)
        for entry in entries:
            uid = entry.get("ID")
            if (entry.get("Parent") != parent or not isinstance(uid, str)
                    or expected.pop(uid, None) != (entry.get("Type"), entry.get("fileType") or None)):
                raise RuntimeError(f"Unexpected {label} entry: {entry}")
        if expected:
            raise RuntimeError(f"Missing {label} entries: {expected}")

    wrong = []
    for digest, (name, selected, header) in uploads.items():
        uid, observed = native[digest]
        print(f"{name}.epub {completed[name]}: header={header}, selected={selected or 'root'}, "
              f"observed={observed or 'root'}, UUID {uid}, SHA-256 {digest}", flush=True)
        if observed != selected:
            wrong.append(name)
    if wrong:
        raise RuntimeError("Stock destination mismatch: " + ", ".join(wrong))
    if mode == "serialized":
        print("Cooperating producers and prefetch serialized. Missing selection refused; "
              "lost reply committed once, no retry or further upload.")


def stock_control(converter, mode="control"):
    """Stage only empty folders and the converter. Never relay HTTP or persist an FB2."""
    if mode not in ("control", "destinations", "serialized"):
        raise ValueError(f"Unknown stock control: {mode}")
    sample = SOURCE / files.DEMO
    if sample.is_symlink() or not sample.is_file() or sample.stat().st_size > 999999:
        raise ValueError("Expected the bundled SampleFB2.fb2 fixture")
    data = sample.read_bytes()
    if hashlib.sha256(data).hexdigest() != files.DEMO_SHA:
        raise ValueError("Unexpected SampleFB2.fb2 digest")
    if converter.is_symlink() or not converter.is_file() or not converter.stat().st_size:
        raise ValueError("Expected the ARM64 fb2-convert binary")

    checkout = emulator.checkout()
    with tempfile.TemporaryDirectory(prefix="stock-", dir=checkout.parent) as tmp:
        work = Path(tmp)
        home = work / "home"
        (work / "samples/Books/Fiction").mkdir(parents=True)
        files.populate(work / "samples", home)
        control = home / "root/control"
        control.mkdir()
        (control / ".disposable").touch()
        shutil.copyfile(converter, control / "fb2-convert").chmod(0o755)
        shutil.copyfile(GUEST / "stock-upload.sh", control / "stock-upload.sh")
        shutil.copyfile(GUEST / "web-guest.sh", home / ".sim-web.sh")
        command = emulator.disposable_command(work, headless=True)
        if any(arg in ("-netdev", "-net", "-nic", "-vnc") or "hostfwd" in arg for arg in command):
            raise RuntimeError("Unexpected simulator network configuration")
        command.extend(["-nic", "none"])
        with socket.socket(socket.AF_UNIX) as serial, subprocess.Popen(command) as process:
            try:
                if web.boot(serial, work, process, "control"):
                    raise RuntimeError("Unexpected FB2 demo in stock control")
                suffix = "" if mode == "control" else f" {mode}"
                header = f"{len(data)} {files.DEMO_SHA} {web.STOCK_JS} {BOOKS} {FICTION}{suffix}\n"
                with serial.makefile("rb") as stream:
                    # Finish the guest's line-oriented read before sending raw bytes.
                    serial.sendall(header.encode())
                    ack = stream.readline(256)
                    if ack != b"SEND\n":
                        raise RuntimeError(f"Guest did not accept the fixture header: {ack!r}")
                    serial.sendall(data)
                    verify_stock(stream, mode)
            finally:
                process.terminate()
    print("Stock upload control passed; disposable guest stopped.")


def create_folders(work):
    # Only this test's disposable guest. The stock page cannot create folders.
    with socket.socket(socket.AF_UNIX) as console:
        console.settimeout(25)
        console.connect(str(work / "console"))
        greeting = b""
        while b"# " not in greeting:
            chunk = console.recv(1024)
            if not chunk or len(greeting) > 4096:
                raise RuntimeError("No guest shell prompt")
            greeting += chunk
        console.sendall(
            b"test -f /home/root/native/.disposable && "
            b"systemd-run --pipe --quiet --wait -p RuntimeMaxSec=15 bash -ec "
            b"'echo \">eensureFolder:WebChecks/Harbour\" > /run/xovi-mb; cat /run/xovi-mb-out'; exit\r"
        )
        while console.recv(4096):
            pass  # The relay resumes at EOF.


def check(port, epub=None):
    def client():
        return HTTPConnection("127.0.0.1", port, timeout=35)

    def response(conn, status):
        with conn.getresponse() as reply:
            body = reply.read()
            assert reply.status == status, (reply.status, body)
            return json.loads(body)

    def listing(parent=""):
        with closing(client()) as conn:
            conn.request("GET", "/documents/" + parent)
            docs = response(conn, 200)
        assert all(d["Parent"] == parent for d in docs), docs
        assert len({d["ID"] for d in docs}) == len(docs), docs
        return {d["ID"]: (d["VisibleName"], d.get("fileType")) for d in docs}

    def begin(conn, parent, title):
        sample = (ROOT / "device-files/SampleFB2.fb2").read_bytes()
        book = sample.replace(b"The Tide Post", title.encode())
        body = (f'--smoke\r\nContent-Disposition: form-data; name="file"; filename="{title}.Fb2"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n').encode() + book + b"\r\n--smoke--\r\n"
        conn.request("POST", "/upload", body[:len(body) // 2], headers={
            "Origin": f"http://127.0.0.1:{port}", "X-FB2-Destination": parent,
            "Content-Type": "multipart/form-data; boundary=smoke", "Content-Length": str(len(body)),
        })
        return body[len(body) // 2:]

    root = listing()
    if epub:
        # Stock uploads don't return a UUID. Require exactly one new EPUB
        # and a working relay after the transfer, within the page's timeout.
        boundary = "smoke-" + os.urandom(16).hex()
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                f'filename="{epub.name}"\r\nContent-Type: application/epub+zip\r\n\r\n').encode()
        body += epub.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        with closing(HTTPConnection("127.0.0.1", port, timeout=30)) as conn:
            start = time.monotonic()
            conn.request("POST", "/upload", body, headers={
                "Origin": f"http://127.0.0.1:{port}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            })
            response(conn, 201)
            elapsed = time.monotonic() - start
        after = listing()
        new_id, = after.keys() - root.keys()
        assert after[new_id][1] == "epub" and after == {**root, new_id: after[new_id]}
        print(f"Stock EPUB: {len(body)} multipart bytes in {elapsed:.2f}s, UUID {new_id}")
        root = after
    outer, = [key for key, (name, _) in root.items() if name == "WebChecks"]
    children = listing(outer)
    inner, = [key for key, (name, _) in children.items() if name == "Harbour"]
    assert not listing(inner)

    # Hold both bodies halfway open. Navigate in both tabs before completing
    # either POST; the serial link may then service them in either order.
    with closing(client()) as a, closing(client()) as b:
        rest_a = begin(a, outer, "East Signal")
        rest_b = begin(b, inner, "West Signal")
        assert not listing(inner) and listing() == root
        a.send(rest_a)
        b.send(rest_b)
        b.close()  # Lose the response after sending every byte.
        east = response(a, 201)

    # Prove the lost request registered *before* retrying. No automatic replay.
    west_id, = listing(inner)
    before = {outer: listing(outer), inner: listing(inner)}
    assert before[inner] == {west_id: ("West Signal", "epub")}, before
    print("Before retry:", before)
    with closing(client()) as retry:
        retry.send(begin(retry, inner, "West Signal"))
        west = response(retry, 201)
    print("Confirmed:", east, west)
    assert east["status"] == west["status"] == "verified"
    assert east["location"] == "My files/WebChecks/East Signal"
    assert west["location"] == "My files/WebChecks/Harbour/West Signal"
    assert west["uuid"] == west_id and UUID(east["uuid"]) != UUID(west_id)
    assert before[outer] == {**children, east["uuid"]: ("East Signal", "epub")}
    assert listing() == root and all(listing(key) == docs for key, docs in before.items())


def timeout(*_):
    raise TimeoutError("Disposable web smoke test phase exceeded four minutes")


def main():
    if not __debug__:
        sys.exit("Run without -O: this smoke test uses assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--epub", type=Path, help="also test a stock EPUB upload before the FB2 checks")
    mode.add_argument("--stock-control", type=Path, metavar="CONVERTER",
                      help="compare raw FB2 and guest-converted EPUB without extensions or a relay")
    mode.add_argument("--stock-destinations", type=Path, metavar="CONVERTER",
                      help="check selected vs committed EPUB parents under stock navigation and upload overlap")
    mode.add_argument("--stock-serialized", type=Path, metavar="CONVERTER",
                      help="serialize cooperating stock selections, uploads and prefetches")
    args = parser.parse_args()
    signal.signal(signal.SIGALRM, timeout)
    for control in ("control", "destinations", "serialized"):
        converter = getattr(args, "stock_" + control)
        if not converter:
            continue
        try:
            stock_control(converter, control)
        except RuntimeError as exc:
            sys.exit(f"Stock control failed: {exc}")
        return
    work = None
    with subprocess.Popen([sys.executable, "-B", "-u", "-m", "scripts.sim", "native", "--headless"],
                          env={**os.environ, "REMARKABLE_FB2_WEB_PORT": ""},
                          stdout=subprocess.PIPE, text=True) as proc:
        signal.alarm(240)
        try:
            for line in proc.stdout:
                print(line, end="", flush=True)
                if line.startswith("Temporary guest: "):
                    work = Path(line.split(": ", 1)[1].strip())
                if line.startswith("Stock web interface ready: "):
                    if work is None:
                        raise RuntimeError("Native launcher did not identify a disposable guest")
                    # Cold QEMU startup can consume nearly the whole alarm.
                    # Keep the individual HTTP timeouts independent of boot.
                    signal.alarm(240)
                    create_folders(work)
                    check(urlsplit(line.split()[-1]).port, args.epub)
                    break
            else:
                raise RuntimeError("Native launcher exited before readiness")
        finally:
            signal.alarm(0)
            if proc.poll() is None:
                if work and (work / "qmp.sock").exists():
                    qmp = work.parent / "eink-emulator/scripts/eink-qmp.py"
                    subprocess.run([sys.executable, "-B", qmp, "--socket", work / "qmp.sock", "quit"],
                                   timeout=10, check=True)
                else:
                    proc.send_signal(signal.SIGINT)
            proc.wait(timeout=20)
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, proc.args)
    print("Web smoke test passed; disposable guest stopped.")


if __name__ == "__main__":
    main()
