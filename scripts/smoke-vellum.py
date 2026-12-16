"""Install signed Vellum packages in a disposable Paper Pro and check one EPUB."""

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


def stage(home):
    native = home / "root/native"
    native.mkdir(parents=True)
    shutil.copyfile(ROOT / "src/packages/remarkable-fb2/VELBUILD", native / "VELBUILD")
    for marker in (".simulator", ".disposable", ".fb2-enabled"):
        (native / marker).touch()
    for source, name in [
        ("scripts/vellum-guest.sh", "native-guest.sh"),
        ("scripts/native-guest.sh", "start.sh"),
        ("scripts/native-register.sh", "native-register.sh"),
        ("scripts/native-folder.jq", "native-folder.jq"),
        ("dist/fb2d", "fb2d"),
        ("dist/fb2-convert", "fb2-convert"),
    ]:
        shutil.copyfile(ROOT / source, native / name)
        (native / name).chmod(0o755)
    private = home / "root/.local/share/remarkable-fb2"
    for name in ("staging", "inbox"):
        (private / name).mkdir(parents=True)
    digest = FILES["stage_seed"](home, ROOT / "device-files/SampleEPUB.epub",
                                 Path("Vellum/Harbour/SampleEPUB.epub"), set())
    (native / "sample.sha256").write_text(digest + "\n")
    fetch(native)


def verify(work, relay):
    if not WEB["web_overlay"](relay):
        raise RuntimeError("Stock JavaScript digest or import hook changed")
    log = (work / "console.log").read_text(errors="replace")
    receipt, = re.findall(rf"Receipt: ({WEB['FOLDER_ID']})\b", log)
    parent = ""
    for name in ("Vellum", "Harbour", "SampleEPUB"):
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
    state = Path(os.getenv("REMARKABLE_FB2_STATE", "/var/tmp/remarkable-fb2"))
    os.chdir(state / "eink-emulator")
    sys.path.insert(0, str(Path.cwd()))
    from eink_emulator.images.common import find_tool

    (ROOT / "target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vellum-", dir=ROOT / "target") as tmp:
        work = Path(tmp)
        stage(work / "home")
        command = FILES["temporary_command"](work, find_tool("mke2fs"))
        command[command.index("mon:stdio")] = f"unix:{work}/serial,server=on,wait=off"
        command[command.index("-display") + 1] = "none"
        with socket.socket(socket.AF_UNIX) as serial, subprocess.Popen(command) as process:
            try:
                if not WEB["boot"](serial, work, process, "native"):
                    raise RuntimeError("FB2 inbox unavailable")
                verify(work, WEB["Relay"](serial))
            finally:
                process.terminate()
    print("Vellum smoke test passed; disposable guest stopped.")


if __name__ == "__main__":
    main()
