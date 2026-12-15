"""Run a reMarkable simulator with Xochitl's USB web interface on localhost."""

import argparse
import errno
import hashlib
import http.client
import http.server
import io
import os
from pathlib import Path
import re
import runpy
import select
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
GET_PATH = re.compile(
    r"/(?:index\.html|favicon-32x32\.png|assets/(?:index\.(?:js|css)|rm_logo\.svg)"
    r"|reMarkable(?:Sans|Serif)\.woff2|documents/(?:[a-f0-9-]{36})?"
    r"|download/[a-f0-9-]{36}/(?:pdf|rmdoc))?"
)


def stage(work, populate):
    samples = work / "samples"
    (samples / "Books").mkdir(parents=True)
    shutil.copyfile(ROOT / "device-files/SampleEPUB.epub", samples / "Reference.epub")
    populate(samples, work / "home")


def boot(serial, work, process, mode):
    from eink_emulator.qmp import QMPClient

    deadline = time.monotonic() + 240
    while not (work / "serial").exists():
        if process.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("QEMU did not open the console")
        time.sleep(0.1)
    serial.connect(str(work / "serial"))
    # Wait for Linux: input during U-Boot interrupts startup.
    sent = False
    output = b""
    tap_at = time.monotonic() + 14
    while time.monotonic() < deadline:
        # Only the disposable extension demos need input during their long
        # setup. Never synthesize taps into a user's saved library.
        if mode != "stock" and time.monotonic() > tap_at:
            with QMPClient(work / "qmp.sock", 5) as qmp:
                qmp.execute("input-send-event", {"events": [
                    {"type": "abs", "data": {"axis": "x", "value": 26000}},
                    {"type": "abs", "data": {"axis": "y", "value": 26000}},
                    {"type": "btn", "data": {"button": "left", "down": True}},
                ]})
                time.sleep(0.1)
                qmp.execute("input-send-event", {"events": [
                    {"type": "btn", "data": {"button": "left", "down": False}},
                ]})
            tap_at = time.monotonic() + 14
        serial.settimeout(1)
        try:
            chunk = serial.recv(4096)
        except TimeoutError:
            continue
        if not chunk:
            break
        with (work / "console.log").open("ab") as log:
            log.write(chunk)
        output = (output + chunk)[-4096:]
        if sent:
            print(chunk.decode(errors="replace"), end="", flush=True)
        if not sent and re.search(rb"root@[\w.-]+:~# ", output):
            print("Guest booted, starting web interface", flush=True)
            serial.sendall(f"exec bash /home/.sim-web.sh {mode}\r".encode())
            sent = True
        if b"WEB_FAILED" in output:
            break
        if b"WEB_READY\n" in output:
            serial.settimeout(45)
            if mode == "native":
                print("Native import ready. See console.log for UUIDs.", flush=True)
            return
    detail = output.split(b"exec bash /home/.sim-web.sh")[-1]
    raise RuntimeError(f"Guest startup failed: {detail[-500:].decode(errors='replace')}")


class ResponseBuffer:
    def __init__(self, data):
        self.data = data

    def makefile(self, *args):
        return io.BytesIO(self.data)


class Relay:
    """Serialize requests on a single binary-clean serial connection."""

    def __init__(self, serial):
        self.serial = serial
        self.stream = serial.makefile("rb")
        self.lock = threading.Lock()
        self.failed = False

    def console(self, client):
        """Loan the UART to one local nc session until the shell exits."""
        with self.lock:
            if self.failed:
                return
            self.failed = True
            self.serial.sendall(b"CONSOLE\n")
            marker = b"\nWEB_RESUMED\n"
            recent = b""
            connected = True
            while True:
                sources = [self.serial, client] if connected else [self.serial]
                readable, _, _ = select.select(sources, [], [])
                if self.serial in readable:
                    data = self.serial.recv(4096)
                    if not data:
                        return
                    recent = (recent + data)[-len(marker):]
                    if recent == marker:
                        self.failed = False
                        return
                    if connected:
                        try:
                            client.sendall(data)
                        except OSError:
                            connected = False
                            self.serial.sendall(b"\x03exit\r")
                if connected and client in readable:
                    try:
                        data = client.recv(4096)
                    except ConnectionError:
                        data = b""
                    if not data:
                        connected = False
                        self.serial.sendall(b"\x03exit\r")
                    else:
                        self.serial.sendall(data)

    def exchange(self, request):
        with self.lock:
            if self.failed:
                raise OSError("Restart the demo to restore the serial link")
            self.failed = True  # Never replay a request after an uncertain reply.
            digest = hashlib.sha256(request).hexdigest()
            self.serial.sendall(f"{len(request)} {digest}\n".encode())
            ack = self.stream.readline(128)
            if ack != b"SEND\n":
                raise OSError(f"Guest did not accept the frame: {ack!r}")
            self.serial.sendall(request)
            line = self.stream.readline(128)
            match = re.fullmatch(rb"HTTP (\d+) ([0-9a-f]{64})\n", line)
            if not match or int(match[1]) > 128 * 1024 * 1024:
                raise OSError(f"Invalid response frame: {line!r}")
            data = self.stream.read(int(match[1]))
            if hashlib.sha256(data).hexdigest().encode() != match[2]:
                raise OSError("Serial response checksum mismatch")
            self.failed = False
        with http.client.HTTPResponse(ResponseBuffer(data)) as response:
            response.begin()
            return response.status, response.headers, response.read()


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if not GET_PATH.fullmatch(self.path):
            self.send_error(404)
            return
        self.forward()

    def do_POST(self):
        if self.path != "/upload":
            self.send_error(404)
            return
        if self.headers.get("Origin") != self.server.origin:
            self.send_error(403)
            return
        content_type = self.headers.get("Content-Type", "")
        if not re.fullmatch(r"multipart/form-data; boundary=[a-zA-Z0-9._-]{1,100}", content_type):
            self.send_error(415)
            return
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,8}", length) or not 0 < int(length) <= 15 * 1024 * 1024:
            self.send_error(413)
            return
        self.forward(content_type, int(length))

    def forward(self, content_type=None, size=0):
        if ("http://" + self.headers.get("Host", "") != self.server.origin
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            self.send_error(403)
            return
        header = f"{self.command} {self.path} HTTP/1.1\r\nHost: 10.11.99.1\r\nConnection: close\r\n"
        if content_type:
            header += f"Content-Type: {content_type}\r\nContent-Length: {size}\r\n"
        body = self.rfile.read(size)
        if len(body) != size:
            self.send_error(400)
            return
        try:
            status, headers, data = self.server.relay.exchange((header + "\r\n").encode() + body)
        except (OSError, http.client.HTTPException) as exc:
            self.log_error("%s", exc)
            self.send_error(502)
            return
        self.send_response(status)
        for key in ("Content-Type", "Content-Disposition", "Content-Encoding"):
            if key in headers:
                self.send_header(key, headers[key])
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def web_server(port):
    """Use a unique loopback port for concurrent launches, unless pinned."""
    if port is None:
        value = os.getenv("REMARKABLE_FB2_WEB_PORT")
        port = int(value) if value else None
    for candidate in (range(8088, 8188) if port is None else [port]):
        try:
            return http.server.ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
        except OSError as exc:
            if port is not None or exc.errno != errno.EADDRINUSE:
                raise
    raise RuntimeError("No free simulator web port; set REMARKABLE_FB2_WEB_PORT")


def launch_web(work, command, *, mode="stock", port=None, headless=False):
    if mode not in ("stock", "native", "koreader"):
        raise ValueError(mode)
    command = command.copy()
    command[command.index("mon:stdio")] = f"unix:{work}/serial,server=on,wait=off"
    if headless:
        command[command.index("-display") + 1] = "none"
    with web_server(port) as server, socket.socket(socket.AF_UNIX) as console, \
            socket.socket(socket.AF_UNIX) as serial:
        server.origin = f"http://127.0.0.1:{server.server_port}"
        print(f"Starting simulator web interface: {server.origin}/", flush=True)
        with subprocess.Popen(command) as process:
            try:
                boot(serial, work, process, mode)
                server.relay = Relay(serial)
                status, _, _ = server.relay.exchange(
                    b"GET / HTTP/1.1\r\nHost: 10.11.99.1\r\nConnection: close\r\n\r\n"
                )
                if status != 200:
                    raise RuntimeError(f"Xochitl returned HTTP {status} for the web interface")
                console.bind(str(work / "console"))
                console.listen(1)
                print(f"Console (pauses web until exit): nc -U {shlex.quote(str(work / 'console'))}")
                print(f"Stock web interface ready: {server.origin}/", flush=True)
                while process.poll() is None:
                    ready, _, _ = select.select([server, console], [], [], 0.5)
                    if console in ready:
                        with console.accept()[0] as client:
                            server.relay.console(client)
                    if server in ready:
                        server.handle_request()
                if process.returncode:
                    raise subprocess.CalledProcessError(process.returncode, command)
            finally:
                if process.poll() is None:
                    process.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--saved", choices=["paperpro", "remarkable1", "remarkable2"])
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    os.chdir(Path(os.getenv("REMARKABLE_FB2_STATE", "/var/tmp/remarkable-fb2")) / "eink-emulator")
    sys.path.insert(0, str(Path.cwd()))
    from eink_emulator.images.common import find_tool

    files = runpy.run_path(str(ROOT / "scripts/device-files.py"))
    with tempfile.TemporaryDirectory(dir=Path.cwd().parent, prefix="web-") as tmp:
        work = Path(tmp)
        if args.saved:
            command = shlex.split(subprocess.check_output(
                ["./eink", "run", args.saved, "--dry-run"], text=True))
            if sys.platform == "darwin":
                command[command.index("-display") + 1] = "cocoa,show-cursor=on,zoom-to-fit=on"
            command.extend(["-qmp", f"unix:{work}/qmp.sock,server=on,wait=off"])
        else:
            print(f"Disposable guest: {work}", flush=True)
            stage(work, files["populate"])
            command = files["temporary_command"](work, find_tool("mke2fs"))
        launch_web(work, command, port=args.port, headless=args.headless)


if __name__ == "__main__":
    main()
