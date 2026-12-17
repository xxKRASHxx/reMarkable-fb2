"""Run a reMarkable simulator with Xochitl's USB web interface on localhost."""

import errno
import hashlib
import http.client
import http.server
import io
import json
import os
from pathlib import Path
import re
import select
import shlex
import socket
import subprocess
import threading
import time

FOLDER_ID = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
GET_PATH = re.compile(
    r"/(?:index\.html|favicon-32x32\.png|assets/(?:index\.(?:js|css)|rm_logo\.svg)"
    rf"|reMarkable(?:Sans|Serif)\.woff2|documents/(?:{FOLDER_ID})?"
    rf"|download/{FOLDER_ID}/(?:pdf|rmdoc))?"
)
STOCK_JS = "93b539f7163759a555263636376c045d2823372dd632cc4ff7f725723736a49b"
IMPORT_HOOK = b"T.useMemo(()=>({exportFile:f,importFiles:p}),[f,p])"
MAX_UPLOAD = 15 * 1024 * 1024


def stock_asset(relay):
    """Pin the actual served asset. The firmware and daemon gates are in web-guest.sh."""
    status, headers, data = relay.exchange(
        b"GET /assets/index.js HTTP/1.1\r\nHost: 10.11.99.1\r\nConnection: close\r\n\r\n"
    )
    if (status != 200 or headers.get("Content-Encoding")
            or hashlib.sha256(data).hexdigest() != STOCK_JS or data.count(IMPORT_HOOK) != 1):
        print("Unrecognized stock web asset; FB2 uploads disabled.", flush=True)
        return None
    return status, headers, data


def web_overlay(relay):
    asset = stock_asset(relay)
    if not asset:
        return None
    status, headers, data = asset
    try:
        hook = Path(__file__).with_name("web-import.js").read_bytes()
    except OSError as exc:
        print(f"Cannot read FB2 overlay; keeping stock page: {exc}", flush=True)
        return None
    # G3's original picker callback p still handles every native format.
    return status, headers, data.replace(IMPORT_HOOK, b"(" + hook + b")(T,Nn,p,f)")


def upload_part(body, boundary):
    """Accept exactly the single file part emitted by the stock FormData uploader.

    Reject ambiguous envelopes *before* deciding which parser should receive them.
    The original multipart bytes, including native filenames, go to Xochitl unchanged.
    """
    marker = b"--" + boundary
    end = b"\r\n" + marker + b"--"
    if body.endswith(b"\r\n"):
        body = body[:-2]
    if not body.startswith(marker + b"\r\n") or not body.endswith(end):
        raise ValueError("Invalid multipart framing")
    part = body[len(marker) + 2:-len(end)]
    split = part.find(b"\r\n\r\n", 0, 4096)
    if split < 0 or b"\n" + marker in part or len(part) == split + 4:
        raise ValueError("Expected a single nonempty part")
    header = re.fullmatch(
        rb'Content-Disposition: form-data; name="file"; filename="([^"\r\n]{1,255})"'
        rb'(?:\r\nContent-Type: ([\w.+-]+/[\w.+-]+))?', part[:split], re.I)
    if not header:
        raise ValueError("Invalid file headers")
    name = header[1].decode("utf-8")
    if (not name.isprintable() or name != name.strip()
            or re.search(r'[/\\:]|%(?:00|0a|0d|22|2f|5c)', name, re.I)):
        raise ValueError("Invalid filename")
    stem, _, suffix = name.rpartition(".")
    suffix = suffix.lower()
    if not stem.strip(". ") or suffix not in ("fb2", "epub", "pdf", "rmdoc"):
        raise ValueError("Unsupported format")
    mime = (header[2] or b"").lower()
    if suffix == "fb2":
        if mime not in (b"", b"application/octet-stream", b"text/plain", b"text/xml",
                        b"application/xml", b"application/fb2", b"application/x-fb2",
                        b"application/fb2+xml", b"application/x-fb2+xml", b"application/x-fictionbook",
                        b"application/fictionbook+xml", b"application/x-fictionbook+xml"):
            raise ValueError("Unexpected FB2 media type")
    elif b"fb2" in mime or b"fictionbook" in mime:
        raise ValueError("Conflicting file type")
    return name, part[split + 4:]


# #region agent log
def reboot_trace(hypothesis, location, message, **data):
    record = json.dumps(dict(sessionId="08af6f", runId=f"before-{os.getpid()}",
                             hypothesisId=hypothesis, location=location, message=message,
                             data=data, timestamp=time.time_ns() // 1_000_000))
    path = Path(__file__).resolve().parents[2] / ".cursor/debug-08af6f.log"
    try:
        path.parent.mkdir(exist_ok=True)
        with path.open("a") as out:
            print(record, file=out)
    except OSError:
        pass
    if os.environ.get("GITHUB_ACTIONS"):
        print(record, flush=True)
# #endregion


class VellumBoot:
    """Consume each console line once. Never send input during a reboot."""

    def __init__(self):
        self.phase = "initial prompt"
        self.pending = b""
        self.boot_id = None
        self.deadline = time.monotonic() + 240

    def receive(self, serial, chunk):
        *lines, self.pending = (self.pending + chunk).split(b"\n")
        for raw in lines:
            line = raw.rstrip(b"\r").decode(errors="replace")
            # #region agent log
            if line.startswith(("U-Boot SPL ", "Reset cause:", "Starting kernel ...",
                                "VELLUM_REBOOT ", "VELLUM_RESUMED ")):
                reboot_trace("A", "web.py:receive", "Boot evidence", phase=self.phase,
                             marker=line.split()[0], boot_changed=(
                                 line.split()[-1] != self.boot_id if line.startswith("VELLUM_RESUMED ") else None))
            elif re.fullmatch(r"TRACE_RESUME (entered|started|inputs|service|preserved)", line):
                reboot_trace("B", "web.py:receive", "Guest checkpoint", checkpoint=line.split()[1])
            elif line == "exec bash /home/root/vellum-test/vellum-guest.sh resume":
                reboot_trace("B", "web.py:receive", "Resume command echoed")
            elif line == "TRACE_RESUME same-boot":
                reboot_trace("A", "web.py:receive", "Resume ran on original boot")
            # #endregion
            # #region agent log
            if re.fullmatch(r"TRACE_OVERLAY (before|after)-add [\w .=:-]+", line):
                reboot_trace("E,F,G", "web.py:receive", "Overlay snapshot", evidence=line)
            elif line.endswith(("Unmounting /etc overlay...", "Mounts restored to normal state",
                                "umount: /etc: target is busy.")):
                reboot_trace("G", "web.py:receive", "Mount helper", event=line.strip()[-36:])
            elif re.fullmatch(r"TRACE_OVERLAY failure [\w .=:-]+", line):
                reboot_trace("E,F,G", "web.py:receive", "Overlay at failure", evidence=line)
            # #endregion
            if (self.phase == "ready" or "WEB_FAILED" in line
                    or re.search(r"NATIVE_(?:READY|FAILED)|/home/root/native/|native-fb2d|sim-register\.sh", line)):
                raise RuntimeError(f"Unexpected Vellum console output: {line}")
            if line.startswith("VELLUM_REBOOT"):
                match = re.fullmatch(rf"VELLUM_REBOOT ({FOLDER_ID})", line)
                if self.phase != "reboot request" or not match:
                    raise RuntimeError(f"Invalid reboot request: {line}")
                self.boot_id = match[1]
                self.phase = "kernel startup"
                self.deadline = time.monotonic() + 240
            elif line == "Starting kernel ..." or re.match(r"\[\s*0\.\d+\] ", line):
                # A getty can respawn on the old boot. Require U-Boot's
                # kernel handoff or a fresh kernel uptime before the prompt.
                if self.phase == "kernel startup":
                    self.phase = "new prompt"
                elif self.phase not in ("initial prompt", "new prompt"):
                    raise RuntimeError("Unexpected kernel restart")
            elif line.startswith("VELLUM_RESUMED"):
                match = re.fullmatch(rf"VELLUM_RESUMED ({FOLDER_ID})", line)
                if self.phase != "resume confirmation" or not match or match[1] == self.boot_id:
                    raise RuntimeError(f"Invalid resume confirmation: {line}")
                self.phase = "stock web"
            elif line.startswith("WEB_READY"):
                if self.phase != "stock web" or line != "WEB_READY":
                    raise RuntimeError(f"Unexpected web readiness during {self.phase}: {line}")
                self.phase = "ready"

        # The login shell doesn't terminate its prompt with a newline. Consume
        # it here so neither its echo nor an earlier boot can trigger resume.
        if self.phase in ("initial prompt", "new prompt") and re.search(rb"root@[\w.-]+:~# $", self.pending):
            resume = self.phase == "new prompt"
            print("Resuming Vellum checks" if resume else "Testing signed Vellum packages offline", flush=True)
            command = b"exec bash /home/root/vellum-test/vellum-guest.sh"
            serial.sendall(command + (b" resume\r" if resume else b"\r"))
            # #region agent log
            reboot_trace("A", "web.py:receive", "Sent command at shell prompt",
                         phase=self.phase, resume=resume)
            # #endregion
            self.pending = b""
            self.phase = "resume confirmation" if resume else "reboot request"
            self.deadline = time.monotonic() + 600
        if self.phase == "ready" and self.pending:
            raise RuntimeError("Unexpected data after stock WEB_READY")
        if len(self.pending) > 65536:
            raise RuntimeError("Overlong Vellum console line")


def boot(serial, work, process, mode):
    deadline = time.monotonic() + 240
    while not (work / "serial").exists():
        if process.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("QEMU did not open the console")
        time.sleep(0.1)
    serial.connect(str(work / "serial"))
    # Wait for Linux: input during U-Boot interrupts startup.
    vellum = VellumBoot() if mode == "vellum" else None
    sent = False
    output = b""
    tap_at = time.monotonic() + 14
    while time.monotonic() < deadline:
        # Only the disposable extension demos need input during their long
        # setup. Never synthesize taps into a user's saved library.
        if mode not in ("stock", "vellum") and time.monotonic() > tap_at:
            from eink_emulator.qmp import QMPClient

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
        if vellum:
            vellum.receive(serial, chunk)
            if vellum.phase == "ready":
                serial.settimeout(45)
                return False
            sent = vellum.phase not in ("initial prompt", "kernel startup", "new prompt")
            deadline = vellum.deadline
            continue
        if not sent and re.search(rb"root@[\w.-]+:~# ", output):
            print("Guest booted, starting web interface", flush=True)
            serial.sendall(f"exec bash /home/.sim-web.sh {mode}\r".encode())
            sent = True
        if b"WEB_FAILED" in output:
            # #region agent log
            if mode == "native":
                facts = re.findall(rb"^TRACE_UNIT (?:native-fb2d|xochitl|event) [\w= -]+\r?$",
                                   output, re.M)
                reboot_trace("H,I,J", "web.py:boot", "Native startup failure",
                             units=[fact.decode().strip() for fact in facts])
            # #endregion
            break
        ready = re.search(rb"WEB_READY( FB2)?\n", output)
        if ready:
            serial.settimeout(45)
            if mode == "native":
                print("Native import ready. See console.log for UUIDs.", flush=True)
            return bool(ready[1])
    if vellum:
        raise RuntimeError(f"Guest stopped or timed out waiting for {vellum.phase}: "
                           f"{output[-500:].decode(errors='replace')}")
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

    def exchange(self, request, *, inbox=False):
        with self.lock:
            if self.failed:
                raise OSError("Restart the demo to restore the serial link")
            self.failed = True  # Never replay a request after an uncertain reply.
            digest = hashlib.sha256(request).hexdigest()
            tag = " FB2" if inbox else ""
            self.serial.sendall(f"{len(request)} {digest}{tag}\n".encode())
            ack = self.stream.readline(128)
            if ack != b"SEND\n":
                raise OSError(f"Guest did not accept the frame: {ack!r}")
            self.serial.sendall(request)
            line = self.stream.readline(128)
            match = re.fullmatch(rb"HTTP (\d+) ([0-9a-f]{64})\n", line)
            if not match or int(match[1]) > 128 * 1024 * 1024:
                raise OSError(f"Invalid response frame: {line!r}")
            data = self.stream.read(int(match[1]))
            if len(data) != int(match[1]) or hashlib.sha256(data).hexdigest().encode() != match[2]:
                raise OSError("Serial response checksum mismatch")
            self.failed = False
        with http.client.HTTPResponse(ResponseBuffer(data)) as response:
            response.begin()
            return response.status, response.headers, response.read()

    def submit(self, name, destination, payload):
        metadata = {"originalName": name, "source": "web", "destination": destination}
        request = json.dumps(metadata, ensure_ascii=True).encode() + b"\n" + payload
        status, headers, data = self.exchange(request, inbox=True)
        result = {202: "queued", 409: "uncertain", 422: "error", 503: "unavailable"}
        if status == 201 or (status == 409 and data):
            # The guest verifies the archived bytes, native EPUB and current path.
            # Bind that result to this transfer before reporting it to the page.
            uuid = headers.get("X-FB2-UUID", "")
            try:
                receipt = json.loads(data)
            except ValueError as exc:
                raise OSError("Invalid FB2 receipt") from exc
            prefix = "My files/" if status == 201 else "Trash/"
            if (not re.fullmatch(FOLDER_ID, uuid) or not isinstance(receipt, dict)
                    or receipt.get("originalFormat") != "fb2" or receipt.get("targetFormat") != "epub"
                    or not isinstance(receipt.get("location"), str)
                    or not receipt["location"].startswith(prefix) or receipt["location"] == prefix
                    or receipt.get("sha256") != hashlib.sha256(payload).hexdigest()):
                raise OSError("Unconfirmed FB2 receipt")
            response = {"status": "verified" if status == 201 else "trash",
                        "uuid": uuid, "location": receipt["location"]}
        elif status in result:
            response = {"status": result[status]}
            if status == 409:
                status = 202
        else:
            raise OSError("Unexpected inbox response")
        return status, {"Content-Type": "application/json"}, json.dumps(response).encode()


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
        if self.headers.get_all("Origin") != [self.server.origin]:
            self.send_error(403)
            return
        if ("Transfer-Encoding" in self.headers or any(
                len(self.headers.get_all(field, [])) > 1
                for field in ("Content-Type", "Content-Length", "X-FB2-Destination"))):
            self.send_error(400)
            return
        content_type = self.headers.get("Content-Type", "")
        if not re.fullmatch(r"multipart/form-data; boundary=[a-zA-Z0-9._-]{1,100}", content_type):
            self.send_error(415)
            return
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,8}", length) or not 0 < int(length) <= MAX_UPLOAD:
            self.send_error(413)
            return
        self.forward(content_type, int(length))

    def forward(self, content_type=None, size=0):
        if (self.headers.get_all("Host") != [self.server.origin.removeprefix("http://")]
                or "cross-site" in self.headers.get_all("Sec-Fetch-Site", [])):
            self.send_error(403)
            return
        body = self.rfile.read(size)
        if len(body) != size:
            self.send_error(400)
            return
        try:
            if self.path == "/assets/index.js" and self.server.overlay:
                status, headers, data = self.server.overlay
            else:
                status, headers, data = self.route(content_type, body)
        except ValueError:
            self.send_error(400)
            return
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

    def route(self, content_type, body):
        header = f"{self.command} {self.path} HTTP/1.1\r\nHost: 10.11.99.1\r\nConnection: close\r\n"
        if content_type:
            name, payload = upload_part(body, content_type.split("=")[1].encode())
            folder = self.headers.get("X-FB2-Destination")
            if name.lower().endswith(".fb2"):
                if not self.server.overlay:
                    return 503, {"Content-Type": "application/json"}, b'{"status":"unavailable"}'
                if folder == "root":
                    folder = ""
                elif not folder or not re.fullmatch(FOLDER_ID, folder):
                    raise ValueError("Missing or invalid FB2 destination")
                return self.server.relay.submit(name, folder, payload)
            if folder is not None:
                raise ValueError("Unexpected FB2 destination for a native upload")
            header += f"Content-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
        return self.server.relay.exchange((header + "\r\n").encode() + body)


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


def launch_web(work, command, *, mode="stock", port=None, require_fb2=False):
    if mode not in ("stock", "native", "koreader"):
        raise ValueError(mode)
    command = [*command, "-qmp", f"unix:{work}/qmp.sock,server=on,wait=off"]
    with web_server(port) as server, socket.socket(socket.AF_UNIX) as console, \
            socket.socket(socket.AF_UNIX) as serial:
        server.origin = f"http://127.0.0.1:{server.server_port}"
        print(f"Starting simulator web interface: {server.origin}/", flush=True)
        with subprocess.Popen(command) as process:
            try:
                fb2_ready = boot(serial, work, process, mode)
                server.relay = Relay(serial)
                status, _, _ = server.relay.exchange(
                    b"GET / HTTP/1.1\r\nHost: 10.11.99.1\r\nConnection: close\r\n\r\n"
                )
                if status != 200:
                    raise RuntimeError(f"Xochitl returned HTTP {status} for the web interface")
                server.overlay = web_overlay(server.relay) if fb2_ready else None
                if require_fb2 and not server.overlay:
                    raise RuntimeError("Native FB2 import or web overlay unavailable")
                if server.overlay:
                    print("FB2 enabled for Import and drop.", flush=True)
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
