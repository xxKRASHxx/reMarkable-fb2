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


def artifact_bytes(source):
    if source.is_symlink() or not source.is_file() or not source.stat().st_size:
        raise ValueError(f"Expected a regular test artifact: {source}. Run make package-test.")
    return source.read_bytes()


def stage_artifacts(test, artifacts):
    # package.sh records one release candidate, even if dist contains older APKs.
    dist = artifacts.parent
    record = artifact_bytes(dist / "package-build.txt").decode()
    candidates = re.findall(
        r"^[0-9a-f]{64}  (aarch64/remarkable-fb2-[\w.+-]+-r[0-9]+\.apk)$", record, re.M)
    if len(candidates) != 1:
        raise ValueError("Expected one aarch64 candidate in package-build.txt")
    canonical = {"base.apk": candidates[0], "vellum-dev.rsa.pub": "vellum-dev.rsa.pub"}
    hashes = {}
    for name in ("base.apk", "upgrade.apk", "vellum-dev.rsa.pub"):
        source = artifacts / name
        data = artifact_bytes(source)
        if name.endswith(".pub") and not re.fullmatch(
                rb"-----BEGIN PUBLIC KEY-----\s+[A-Za-z0-9+/=\s]+-----END PUBLIC KEY-----\s*",
                data):
            raise ValueError(f"Expected a public signing key: {source}")
        digest = hashlib.sha256(data).hexdigest()
        if name in canonical:
            path = canonical[name]
            recorded = re.findall(rf"^([0-9a-f]{{64}})  {re.escape(path)}$", record, re.M)
            if recorded != [digest] or artifact_bytes(dist / path) != data:
                raise ValueError(f"{name} does not match the recorded build output {path}")
        hashes[name] = digest
        (test / name).write_bytes(data)
    if hashes["upgrade.apk"] == hashes["base.apk"]:
        raise ValueError("Expected a distinct upgrade APK")
    manifest = "".join(f"{digest}  {name}\n" for name, digest in hashes.items())
    (test / "artifacts.sha256").write_text(manifest)
    print(f"Testing {candidates[0]} and test-only upgrade (SHA-256):\n{manifest}", end="", flush=True)


def stage(home, artifacts=ARTIFACTS):
    # Never layer the package test over an existing home or demo installation.
    if home.is_symlink() or (home.exists() and any(home.iterdir())):
        raise ValueError("Expected an empty disposable home")
    test = home / "root/vellum-test"
    test.mkdir(parents=True)
    (test / ".disposable").touch()
    stage_artifacts(test, artifacts)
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


def receipts(log):
    passed = "Vellum lifecycle passed; native book and annotation unchanged"
    labels = ("Receipt:", "VELLUM_REBOOT", "VELLUM_RESUMED", "Drive receipt:")
    prefixes = labels + ("Vellum lifecycle", "WEB_READY", "WEB_FAILED", "NATIVE_")
    markers = [line for line in log.splitlines() if line.startswith(prefixes)]
    if passed not in markers:
        raise RuntimeError("Guest did not finish purge and native integrity checks")
    # Bind each receipt to its own phase, not a later duplicate or retry.
    if (markers[len(labels):] != [passed, "WEB_READY"] or any(
            not re.fullmatch(rf"{label} {WEB['FOLDER_ID']}", line)
            for label, line in zip(labels, markers))):
        raise RuntimeError(f"Missing or unexpected lifecycle evidence: {markers}")
    book, before, after, drive = (line.rsplit(" ", 1)[1] for line in markers[:len(labels)])
    if before == after or book == drive:
        raise RuntimeError("Reused boot or receipt UUID")
    return book, drive


def verify(work, relay):
    book, drive = receipts((work / "console.log").read_text(errors="replace"))
    if not WEB["stock_asset"](relay):
        raise RuntimeError("Stock JavaScript digest or import hook changed")
    seen = set()

    def listing(parent, *expected):
        request = f"GET /documents/{parent} HTTP/1.1\r\nHost: 10.11.99.1\r\nConnection: close\r\n\r\n"
        status, _, body = relay.exchange(request.encode())
        if status != 200:
            raise RuntimeError(f"Listing failed: HTTP {status}")
        entries = json.loads(body)
        if not isinstance(entries, list) or len(entries) != len(expected):
            raise RuntimeError(f"Expected only {expected} under {parent!r}: {entries}")
        result = {}
        for entry in entries:
            if not isinstance(entry, dict):
                raise RuntimeError(f"Invalid listing entry: {entry}")
            name, uid = entry.get("VisibleName"), entry.get("ID")
            if (name not in expected or name in result or entry.get("Parent") != parent
                    or not isinstance(uid, str) or not re.fullmatch(WEB["FOLDER_ID"], uid)
                    or uid in seen):
                raise RuntimeError(f"Unexpected folder chain or duplicate: {entry}")
            seen.add(uid)
            result[name] = entry
            print(f"{name}: {uid} parent={parent}")
        return result

    def folder_id(entry):
        if (entry.get("Type", "CollectionType") != "CollectionType"
                or entry.get("fileType") not in (None, "")):
            raise RuntimeError(f"Expected a folder: {entry}")
        return entry["ID"]

    root = listing("", "Vellum", "Offline")
    for outer, inner, title, receipt in (
        ("Vellum", "Harbour", "SampleFB2", book),
        ("Offline", "Fiction", "DriveBook", drive),
    ):
        outer_id = folder_id(root[outer])
        inner_id = folder_id(listing(outer_id, inner)[inner])
        entry = listing(inner_id, title)[title]
        if (entry["ID"] != receipt or entry.get("fileType") != "epub"
                or entry.get("Type", "DocumentType") != "DocumentType"):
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
