"""Exercise two signed local APKs in a disposable Paper Pro, never a saved machine."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FILES = runpy.run_path(str(ROOT / "scripts/device-files.py"))
WEB = runpy.run_path(str(ROOT / "scripts/sim-web.py"))
ARTIFACTS = ROOT / "dist/vellum-test"
MODEL = "remarkable-paper-pro"
FEED = "https://packages.vellum.delivery/aarch64"
PACKAGES = (
    "librarian=0.4.0-r0", "xovi=0.3.3-r3", "xovi-extensions=19.0.1-r1",
    "xovi-message-broker=19.0.1-r1", "jq=1.8.1-r3", "mount-utils=1.2.0-r1",
)


def fetch(directory):
    # The release bootstrap verifies both executables and the repository signing key.
    for repo, tag, name in [
        ("vellum-cli", "v0.3.3", "bootstrap.sh"),
        ("vellum-cli", "v0.3.3", "vellum-linux-arm64"),
        ("apk-tools", "v3.0.7", "apk-aarch64"),
    ]:
        subprocess.run(["gh", "release", "download", tag, "-R", f"vellum-dev/{repo}",
                        "-p", name, "-D", directory], check=True)
    digest = hashlib.sha256((directory / "bootstrap.sh").read_bytes()).hexdigest()
    if digest != "ae062f89dad4e3d5e6e44c1314293d966013a0d75a875e689503a5d005a61b53":
        raise ValueError("Unexpected Vellum bootstrap")
    with (directory / "packages.rsa.pub").open("wb") as key:
        subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
                        "repos/vellum-dev/vellum/contents/keys/packages.rsa.pub"
                        "?ref=ed63966a337ab027eecfa2df768383a2edd83c06"], stdout=key, check=True)

    # Keep the complete signed index. apk must find the selected versions there.
    repo = directory / "aarch64"
    repo.mkdir()
    (directory / "packages").write_text("\n".join(PACKAGES) + "\n")
    for name in ["APKINDEX.tar.gz", *(p.replace("=", "-") + ".apk" for p in PACKAGES)]:
        subprocess.run(["curl", "-fsSL", "--retry", "2", "-o", repo / name, f"{FEED}/{name}"],
                       check=True)
    index = (repo / "APKINDEX.tar.gz").read_bytes()
    print("APKINDEX.tar.gz SHA-256:", hashlib.sha256(index).hexdigest(), flush=True)


def stage(home, artifacts=ARTIFACTS):
    test = home / "root/vellum-test"
    test.mkdir(parents=True)
    (test / ".disposable").touch()
    for name in ("base.apk", "upgrade.apk", "vellum-dev.rsa.pub"):
        source = artifacts / name
        if source.is_symlink() or not source.is_file() or not source.stat().st_size:
            raise ValueError(f"Expected a regular test artifact: {source}. Run make package-test.")
        if name.endswith(".pub") and not re.fullmatch(
                rb"-----BEGIN PUBLIC KEY-----\s+[A-Za-z0-9+/=\s]+-----END PUBLIC KEY-----\s*",
                source.read_bytes()):
            raise ValueError(f"Expected a public signing key: {source}")
        shutil.copyfile(source, test / name)
    shutil.copyfile(ROOT / "scripts/vellum-guest.sh", test / "vellum-guest.sh")
    shutil.copyfile(ROOT / "scripts/web-guest.sh", home / ".sim-web.sh")
    sample = ROOT / "device-files/SampleFB2.fb2"
    if sample.is_symlink() or not sample.is_file():
        raise ValueError("Expected a regular SampleFB2.fb2 fixture")
    data = sample.read_bytes()
    if hashlib.sha256(data).hexdigest() != FILES["DEMO_SHA"]:
        raise ValueError("Expected the bundled SampleFB2.fb2 fixture")
    (test / sample.name).write_bytes(data)
    (test / "sample.sha256").write_text(FILES["DEMO_SHA"] + "\n")
    fetch(test)


def firmware_base():
    from eink_emulator.bases import ensure_base
    from eink_emulator.catalogue import model_definition
    from eink_emulator.firmware import firmware_for
    from eink_emulator.images import image_builder

    definition = model_definition(MODEL)
    base, _ = ensure_base(MODEL, definition, firmware_for(MODEL, definition),
                          image_builder(MODEL, definition))
    return base, definition


def disposable_command(work):
    from eink_emulator.images.common import find_tool
    from eink_emulator.launch import LaunchOptions, RuntimePaths, launch_command
    from eink_emulator.qemu import QEMU_IMG
    from eink_emulator.storage import Machine, storage_lock

    # No saved instance or machine manifest, even for a dry run. Use the pinned
    # launcher's board/boot options with a scratch raw drive and a fresh home.
    with storage_lock():
        base, definition = firmware_base()
        disk = work / "session.raw"
        subprocess.run([QEMU_IMG, "convert", "-f", "qcow2", "-O", "raw", base, disk], check=True)
    offset, length = FILES["home_partition"](disk)
    subprocess.run([
        find_tool("mke2fs"), "-q", "-F", "-t", "ext4", "-b", "4096", "-L", "home",
        "-O", "none,has_journal,filetype,extents,sparse_super,large_file,uninit_bg,dir_nlink,extra_isize",
        "-E", f"offset={offset}", "-d", work / "home", disk, str(length // 4096),
    ], check=True)
    machine = Machine(work, MODEL, base, None, None, "")
    # The pinned launcher's existence check requires a file named disk.qcow2.
    machine.disk.symlink_to(disk.name)
    command, _ = launch_command(machine, definition, runtime=RuntimePaths.for_machine(work),
                                options=LaunchOptions())
    if command.count("-drive") != 1:
        raise ValueError("Unexpected Paper Pro drive configuration")
    command[command.index("-drive") + 1] = f"file={str(disk).replace(',', ',,')},if=sd,index=0,format=raw"
    command[command.index("mon:stdio")] = f"unix:{work}/serial,server=on,wait=off"
    return [*command, "-display", "none"]


def verify(work, relay):
    log = (work / "console.log").read_text(errors="replace")
    if "Vellum lifecycle passed; native book and annotation unchanged" not in log:
        raise RuntimeError("Guest did not finish purge and native integrity checks")
    if not WEB["web_overlay"](relay):
        raise RuntimeError("Stock JavaScript digest or import hook changed")
    receipt, = re.findall(rf"Receipt: ({WEB['FOLDER_ID']})\b", log)
    parent = ""
    for name in ("Vellum", "Harbour", "SampleFB2"):
        request = f"GET /documents/{parent} HTTP/1.1\r\nHost: 10.11.99.1\r\nConnection: close\r\n\r\n"
        status, _, body = relay.exchange(request.encode())
        if status != 200:
            raise RuntimeError(f"Listing failed: HTTP {status}")
        entry, = [item for item in json.loads(body) if item["VisibleName"] == name]
        if entry["Parent"] != parent or not re.fullmatch(WEB["FOLDER_ID"], entry["ID"]):
            raise RuntimeError(f"Unexpected folder chain: {entry}")
        print(f"{name}: {entry['ID']} parent={parent}")
        parent = entry["ID"]
    if entry["fileType"] != "epub" or entry["ID"] != receipt:
        raise RuntimeError(f"Wrong EPUB: {entry}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="prepare the shared firmware base only")
    args = parser.parse_args()
    state = Path(os.getenv("REMARKABLE_FB2_STATE", "/var/tmp/remarkable-fb2"))
    os.chdir(state / "eink-emulator")
    sys.path.insert(0, str(Path.cwd()))
    if args.prepare:
        from eink_emulator.storage import storage_lock

        with storage_lock():
            base, _ = firmware_base()
        print(f"Paper Pro firmware base ready: {base}")
        return

    (ROOT / "target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vellum-", dir=ROOT / "target") as tmp:
        work = Path(tmp)
        stage(work / "home")
        command = disposable_command(work)
        with socket.socket(socket.AF_UNIX) as serial, subprocess.Popen(command) as process:
            try:
                WEB["boot"](serial, work, process, "vellum")
                verify(work, WEB["Relay"](serial))
            finally:
                process.terminate()
    print("Vellum smoke test passed; disposable guest stopped.")


if __name__ == "__main__":
    main()
