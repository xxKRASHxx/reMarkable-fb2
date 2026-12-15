"""Boot a disposable Paper Pro for native EPUB import. No saved guest or network."""

import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
STAGE = runpy.run_path(str(ROOT / "scripts/device-files.py"))
TARGET = ROOT / "target"


def asset(name, digest):
    path = TARGET / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Wrong SHA-256 for {path}")
    return path


def stage(work, args):
    home = work / "home"
    user = home / "root"
    user.mkdir(parents=True)
    reference = ROOT / "device-files/SampleEPUB.epub"
    if args.offline:
        # Rendering control only. Populate an empty tree before the guest exists.
        samples = work / "samples"
        samples.mkdir()
        shutil.copyfile(reference, samples / reference.name)
        shutil.copyfile(args.offline, samples / "Converted.epub")
        STAGE["populate"](samples, home)
        return

    xovi = asset("xovi-aarch64.tar.gz",
                 "32d64d1262ddc984e3235c7d0340a398fe6d5b3efa6a979865f5977b32630d27")
    librarian = asset("librarian-aarch64.so",
                      "40c07675f03dd0c83825c46d311be0c54c71bd3e61bca51657e992033f1a0237")
    subprocess.run(["tar", "-xzf", xovi, "-C", user], check=True)
    base = user / "xovi"
    extensions = base / "extensions.d"
    (extensions / "qt-resource-rebuilder.so").unlink()
    (base / "inactive-extensions/xovi-message-broker.so").rename(extensions / "xovi-message-broker.so")
    shutil.copyfile(librarian, extensions / librarian.name)

    test = user / "native"
    test.mkdir()
    (test / ".disposable").touch()
    shutil.copyfile(reference, test / reference.name)
    for name in ("native-guest.sh", "native-register.sh"):
        shutil.copyfile(ROOT / "scripts" / name, test / name)
        (test / name).chmod(0o755)
    if not args.reference_only:
        for name in ("fb2d", "fb2-converter"):
            shutil.copyfile(ROOT / "dist" / name, test / name)
            (test / name).chmod(0o755)
        inbox = user / ".local/share/remarkable-fb2/inbox"
        inbox.mkdir(mode=0o700, parents=True)
        inbox.parent.chmod(0o700)
        shutil.copyfile(ROOT / "device-files/SampleFB2.fb2", inbox / ".sample.part")


def start(work, process, offline):
    from eink_emulator.qmp import QMPClient

    log = work / "console.log"
    deadline = time.monotonic() + 180
    sent = False
    tap_at = time.monotonic() + 12
    with QMPClient(work / "qmp.sock", 10) as qmp:
        while time.monotonic() < deadline and process.poll() is None:
            output = log.read_bytes() if log.exists() else b""
            if not sent and b"root@remarkable-paper-pro:~# " in output:
                if offline:
                    print("Stock guest booted; open Converted.epub.", flush=True)
                    return True
                with socket.socket(socket.AF_UNIX) as serial:
                    serial.connect(str(work / "console"))
                    serial.sendall(b"/home/root/native/native-guest.sh start\r")
                sent = True
            if b"NATIVE_READY" in output:
                print("Native import ready. See console.log for UUIDs.", flush=True)
                return True
            if b"NATIVE_FAILED" in output:
                break
            if time.monotonic() >= tap_at:
                # Keep the simulator awake while Xochitl and the broker start.
                qmp.execute("input-send-event", {"events": [
                    {"type": "abs", "data": {"axis": "x", "value": 26000}},
                    {"type": "abs", "data": {"axis": "y", "value": 26000}},
                    {"type": "btn", "data": {"button": "left", "down": True}},
                ]})
                time.sleep(0.1)
                qmp.execute("input-send-event", {"events": [
                    {"type": "btn", "data": {"button": "left", "down": False}},
                ]})
                tap_at = time.monotonic() + 12
            time.sleep(0.5)
    print("Startup failed or timed out; inspect console.log and the guest journal.", flush=True)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reference-only", action="store_true", help="test live import without Rust")
    mode.add_argument("--offline", type=Path, metavar="EPUB",
                      help="stage a converted EPUB beside the reference before boot, no extensions")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    if args.offline:
        args.offline = args.offline.resolve(strict=True)
    os.chdir(Path(os.getenv("REMARKABLE_FB2_STATE", "/var/tmp/remarkable-fb2")) / "eink-emulator")
    sys.path.insert(0, str(Path.cwd()))
    from eink_emulator.images.common import find_tool

    with tempfile.TemporaryDirectory(dir=Path.cwd().parent, prefix="native-") as tmp:
        work = Path(tmp)
        stage(work, args)
        command = STAGE["temporary_command"](work, find_tool("mke2fs"))
        command[command.index("mon:stdio")] = (
            f"unix:{work}/console,server=on,wait=off,logfile={work}/console.log"
        )
        if args.headless:
            command[command.index("-display") + 1] = "none"
        print(f"Temporary guest: {work}", flush=True)
        with subprocess.Popen(command) as process:
            try:
                ready = start(work, process, args.offline)
                if process.wait() or not ready:
                    sys.exit("Native simulator run failed")
            finally:
                if process.poll() is None:
                    process.terminate()


if __name__ == "__main__":
    main()
