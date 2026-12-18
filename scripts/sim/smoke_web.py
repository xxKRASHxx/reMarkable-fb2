"""Exercise web uploads on a fresh headless Paper Pro, then discard it."""

import argparse
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit
from uuid import UUID

from . import ROOT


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
    parser.add_argument("--epub", type=Path, help="also test a stock EPUB upload before the FB2 checks")
    args = parser.parse_args()
    signal.signal(signal.SIGALRM, timeout)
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
