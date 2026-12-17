"""Exercise two signed local APKs in a disposable Paper Pro, never a saved machine."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile

from . import GUEST, ROOT, emulator, files, web


ARTIFACTS = ROOT / "dist/vellum-test"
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
    if artifacts.is_symlink() or (dist / "aarch64").is_symlink():
        raise ValueError("Expected regular test artifact directories")
    record = artifact_bytes(dist / "package-build.txt").decode()
    recorded = {}
    for digest, path in re.findall(r"^([0-9a-f]{64})  (.+)$", record, re.M):
        if path in recorded:
            raise ValueError(f"Duplicate build record for {path}")
        recorded[path] = digest
    candidates = [p for p in recorded if p.startswith("aarch64/") and p.endswith(".apk")]
    public_keys = [p for p in recorded if p.endswith(".pub")]
    if len(public_keys) != 1 or public_keys[0] not in ("vellum-dev.rsa.pub", "vellum-release.rsa.pub"):
        raise ValueError("Expected one public signing key in package-build.txt")
    public = public_keys[0]
    candidate = re.fullmatch(
        r"aarch64/(remarkable-fb2-[0-9][0-9a-z._]*)-r(0|[1-9][0-9]*)\.apk",
        candidates[0]) if len(candidates) == 1 else None
    if not candidate:
        raise ValueError("Expected one versioned aarch64 candidate in package-build.txt")
    package, revision = candidate.groups()
    canonical = {"base.apk": candidate[0], public: public}
    # Older local records predate the upgrade checksum. Commit-bound builds
    # always include it and must never accept an unrecorded test revision.
    if "vellum-test/upgrade.apk" in recorded or "SOURCE_COMMIT=" in record:
        canonical["upgrade.apk"] = "vellum-test/upgrade.apk"
    hashes = {}
    for name in ("base.apk", "upgrade.apk", public):
        source = artifacts / name
        data = artifact_bytes(source)
        if name.endswith(".pub") and not re.fullmatch(
                rb"-----BEGIN PUBLIC KEY-----\s+[A-Za-z0-9+/=\s]+-----END PUBLIC KEY-----\s*",
                data):
            raise ValueError(f"Expected a public signing key: {source}")
        digest = hashlib.sha256(data).hexdigest()
        if name in canonical:
            path = canonical[name]
            if recorded.get(path) != digest or artifact_bytes(dist / path) != data:
                raise ValueError(f"{name} does not match the recorded build output {path}")
        hashes[name] = digest
        (test / name).write_bytes(data)
    if hashes["upgrade.apk"] == hashes["base.apk"]:
        raise ValueError("Expected a distinct upgrade APK")
    manifest = "".join(f"{digest}  {name}\n" for name, digest in hashes.items())
    (test / "artifacts.sha256").write_text(manifest)
    (test / "candidate").write_text(f"{package}-r{revision} {package}-r{int(revision)+1} {public}\n")
    print(f"Testing {candidate[0]} and test-only upgrade (SHA-256):\n{manifest}", end="", flush=True)


def stage(home, artifacts=ARTIFACTS):
    # Never layer the package test over an existing home or demo installation.
    if home.is_symlink() or (home.exists() and any(home.iterdir())):
        raise ValueError("Expected an empty disposable home")
    test = home / "root/vellum-test"
    test.mkdir(parents=True)
    (test / ".disposable").touch()
    stage_artifacts(test, artifacts)
    shutil.copyfile(GUEST / "vellum-guest.sh", test / "vellum-guest.sh")
    shutil.copyfile(GUEST / "web-guest.sh", home / ".sim-web.sh")
    sample = ROOT / "device-files/SampleFB2.fb2"
    if sample.is_symlink() or not sample.is_file():
        raise ValueError("Expected a regular SampleFB2.fb2 fixture")
    data = sample.read_bytes()
    if hashlib.sha256(data).hexdigest() != files.DEMO_SHA:
        raise ValueError("Expected the bundled SampleFB2.fb2 fixture")
    (test / sample.name).write_bytes(data)
    (test / "sample.sha256").write_text(files.DEMO_SHA + "\n")
    fetch(test)


def receipts(log):
    passed = "Vellum lifecycle passed; native book and annotation unchanged"
    labels = ("Receipt:", "VELLUM_REBOOT", "VELLUM_RESUMED", "Drive receipt:")
    prefixes = labels + ("Vellum lifecycle", "WEB_READY", "WEB_FAILED", "NATIVE_")
    markers = [line for line in log.splitlines() if line.startswith(prefixes)]
    if passed not in markers:
        raise RuntimeError("Guest did not finish purge and native integrity checks")
    # Bind each receipt to its own phase, not a later duplicate or retry.
    if (markers[len(labels):] != [passed, "WEB_READY"] or any(
            not re.fullmatch(rf"{label} {web.FOLDER_ID}", line)
            for label, line in zip(labels, markers))):
        raise RuntimeError(f"Missing or unexpected lifecycle evidence: {markers}")
    book, before, after, drive = (line.rsplit(" ", 1)[1] for line in markers[:len(labels)])
    if before == after or book == drive:
        raise RuntimeError("Reused boot or receipt UUID")
    return book, drive


def verify(work, relay):
    book, drive = receipts((work / "console.log").read_text(errors="replace"))
    if not web.stock_asset(relay):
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
                    or not isinstance(uid, str) or not re.fullmatch(web.FOLDER_ID, uid)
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


# #region agent log
def trace_resets(work):
    from eink_emulator.qmp import QMPClient, QMPError

    try:
        with QMPClient(work / "qmp.sock", 5) as monitor:
            monitor.socket.settimeout(None)
            web.reboot_trace("C,D", "smoke_vellum.py:trace_resets", "Monitoring QEMU reset events")
            for raw in monitor.stream:
                event = json.loads(raw)
                if event.get("event") in ("RESET", "SHUTDOWN", "WATCHDOG", "GUEST_PANICKED", "SUSPEND"):
                    detail = event.get("data", {})
                    web.reboot_trace("C,D", "smoke_vellum.py:trace_resets", event["event"],
                                     reason=detail.get("reason"), guest=detail.get("guest"),
                                     action=detail.get("action"))
    except (OSError, QMPError, ValueError) as exc:
        web.reboot_trace("C,D", "smoke_vellum.py:trace_resets", "Monitor unavailable",
                         error=type(exc).__name__)
# #endregion


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="prepare the shared firmware base only")
    args = parser.parse_args()
    emulator.checkout()
    if args.prepare:
        emulator.prepare()
        return

    (ROOT / "target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vellum-", dir=ROOT / "target") as tmp:
        work = Path(tmp)
        stage(work / "home")
        command = emulator.disposable_command(work, headless=True)
        # #region agent log
        import threading
        command.extend(["-qmp", f"unix:{work}/qmp.sock,server=on,wait=off"])
        monitor = threading.Thread(target=trace_resets, args=(work,), daemon=True)
        # #endregion
        with socket.socket(socket.AF_UNIX) as serial, subprocess.Popen(command) as process:
            try:
                # #region agent log
                monitor.start()
                # #endregion
                web.boot(serial, work, process, "vellum")
                verify(work, web.Relay(serial))
            finally:
                process.terminate()
    print("Vellum smoke test passed; disposable guest stopped.")


if __name__ == "__main__":
    main()
