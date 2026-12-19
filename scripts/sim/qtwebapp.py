"""Build the unmodified HTTP library twice. Only stock binaries run in QEMU."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile

from . import GUEST, ROOT, emulator, web


HERE = Path(__file__).resolve().parent
CACHE = ROOT / "target/qtwebapp"
IMAGE = "python:3.12-bookworm@sha256:2d10a03cf0a4085327dc68c5e754cca793fef888836d45bc559623fbafe474ad"
COMMIT = "b8e79f0f7b4aefd64b0f6a4b28a659a26cc96713"
SOURCE_SHA = "e3a651fc262a39f3f6ff0dd1035cf486719dbcab78857ac94cdfd51944e9e11e"
SDK = ("https://storage.googleapis.com/remarkable-codex-toolchain/3.27.0.97/ferrari/"
       "remarkable-production-image-5.7.119-ferrari-public-aarch64-toolchain.sh?generation=1779376390778368")
SDK_SHA = "218847107b9fca7bff8fb92db01ef5f74ec3df283a9ff0fe3a6e62b64a8237b4"
ROOTFS_SHA = "3a722c9a695b144aa4bc0d64a4ec90e4a09e3d3c5899669547814beaaaa76673"
HTTP = "libQtWebAppHttpServer.so.1.8.3"
RUNTIMES = ["libQt6Core.so.6.8.2", "libQt6Network.so.6.8.2", "libstdc++.so.6.0.32", "libc.so.6"]
STOCK = {
    "/usr/bin/xochitl": "29b9896b07f59636d910d8a740f6562c502f676a1a70f8814459229d25cc5288",
    f"/usr/lib/{HTTP}": "b674d4dec2a74efb094a050ee0542a70e2a66ad9a875e2be0189de394244c5ba",
}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(path, expected):
    if path.is_symlink() or not path.is_file() or digest(path) != expected:
        raise ValueError(f"Missing or unverified input: {path} (expected SHA-256 {expected})")


def fetch(name, expected, command):
    path = CACHE / name
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=CACHE) as tmp:
            subprocess.run(command, stdout=tmp, check=True)
            verify(Path(tmp.name), expected)
            os.link(tmp.name, path)
    verify(path, expected)
    return path


def container(mounts, command, *, options=(), browser_asset=None):
    args = ["docker", "run", "--rm", "--platform", "linux/arm64", "--network", "none",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user", f"{os.getuid()}:{os.getgid()}"]
    for src, dest in mounts.items():
        args.extend(["-v", f"{src}:{dest}"])
    args.extend([*options, IMAGE, *command])
    if browser_asset is not None:
        args = ["node", ROOT / "tests/qtwebapp_browser.js", *args[1:]]
    subprocess.run(args, input=browser_asset, check=True)


def build(out, source, sdk, tools=None, browser_asset=None, *, check_stock_elf=False):
    out.mkdir()
    mounts = {source: "/source.tar.gz:ro", sdk: "/sdk.sh:ro", out: "/out",
              HERE / "build-qtwebapp.sh": "/build.sh:ro"}
    command = ["bash", "/build.sh"]
    if tools is None:
        if check_stock_elf:
            command.append("check-stock-elf")
        container(mounts, command)
        return
    for name in ("check-epub", "fb2-convert"):
        path = tools.resolve() / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing test executable: {path}")
        mounts[path] = f"/tools/{name}:ro"
    mounts.update({HERE / "upload": "/test:ro", ROOT / "device-files/SampleFB2.fb2": "/sample.fb2:ro"})
    scratch = f"/scratch:rw,noexec,nosuid,nodev,size=16m,mode=0700,uid={os.getuid()},gid={os.getgid()}"
    options = ["--tmpfs", scratch, "--pids-limit", "128"]
    command.append("test-upload")
    if browser_asset is not None:
        options.append("-i")
        command.append("browser")
    container(mounts, command, options=options, browser_asset=browser_asset)


def compare(first, second):
    for name in (HTTP, "unstripped.so", "layout.txt", "runtime.sha256", "compile_commands.json", "link.txt"):
        expected = digest(first / name)
        verify(second / name, expected)
        print(f"Identical {name}: {expected}", flush=True)


def stock_maps(checkout):
    with tempfile.TemporaryDirectory(prefix="qt-", dir=checkout.parent) as tmp:
        work = Path(tmp)
        control = work / "home/root/control"
        control.mkdir(parents=True)
        (control / ".disposable").touch()
        # Use the existing stock control launch slot, with a maps check instead of uploads.
        shutil.copyfile(GUEST / "web-guest.sh", work / "home/.sim-web.sh")
        shutil.copyfile(GUEST / "qtwebapp.sh", control / "stock-upload.sh")
        command = emulator.disposable_command(work, headless=True)
        if any(arg in ("-netdev", "-net", "-nic", "-vnc") or "hostfwd" in arg for arg in command):
            raise RuntimeError("Unexpected simulator network configuration")
        with socket.socket(socket.AF_UNIX) as serial, subprocess.Popen([*command, "-nic", "none"]) as process:
            try:
                if web.boot(serial, work, process, "control"):
                    raise RuntimeError("Unexpected FB2 demo")
                lines = (work / "console.log").read_bytes().splitlines()
                for path, expected in STOCK.items():
                    if f"{expected}  {path}".encode() not in lines:
                        raise RuntimeError(f"Missing stock mapping evidence for {path}")
            finally:
                process.terminate()
    print("Stock Xochitl mapped the pinned HTTP library; disposable guest stopped.", flush=True)


def inspect(image, first, *, check_stock_elf=False):
    from eink_emulator.images.common import find_tool

    debugfs = find_tool("debugfs")
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        stock = Path(tmp)
        libs = [*RUNTIMES, "libQtWebAppGlobal.so.1.8.3", "libgcc_s.so.1", "ld-linux-aarch64.so.1"]
        for path in [*STOCK, *(f"/usr/lib/{lib}" for lib in libs)]:
            dest = stock / Path(path).name
            with dest.open("wb") as stream:
                subprocess.run([debugfs, "-R", f"cat {path}", image], stdout=stream, check=True)
            if path in STOCK:
                verify(dest, STOCK[path])
        expected = "".join(f"{digest(stock / lib)}  {lib}\n" for lib in RUNTIMES)
        if (first / "runtime.sha256").read_text() != expected:
            raise ValueError("SDK target runtimes differ from firmware")
        print("Identical SDK and firmware runtimes:\n" + expected, flush=True)
        command = ["python3", "/abi.py", HTTP]
        if check_stock_elf:
            command.append("--report-layout")
        container({stock: "/stock:ro", first: "/candidate:ro", HERE / "qtwebapp_abi.py": "/abi.py:ro"},
                  command)
        if check_stock_elf and (first / HTTP).read_bytes() != (stock / HTTP).read_bytes():
            raise ValueError("Release is reproducible but the complete ELF differs from stock")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--test-upload", type=Path, metavar="TOOLS", help="isolated ARM64 test only")
    mode.add_argument("--check-stock-elf", action="store_true",
                      help="test exact ELF identity with a Yocto-style work directory, without QEMU")
    parser.add_argument("--browser", action="store_true", help="also connect the pinned picker and drop fixture")
    args = parser.parse_args()
    if args.browser and not args.test_upload:
        parser.error("--browser requires --test-upload")
    asset = None
    if not args.test_upload or args.browser:
        checkout = emulator.checkout()
        image = checkout / "firmware/remarkable-paper-pro/rootfs.img"
        verify(image, ROOTFS_SHA)
        if args.browser:
            from eink_emulator.images.common import find_tool
            asset = subprocess.check_output([find_tool("debugfs"), "-R",
                                             "cat /usr/share/remarkable/webui/assets/index.js", image])
            if hashlib.sha256(asset).hexdigest() != web.STOCK_JS:
                raise ValueError("Unexpected stock browser fixture")
            for test in ("test_native_import.js", "test_native_destination.js"):
                subprocess.run(["node", ROOT / "tests" / test, "--stock-stdin"], input=asset, check=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    source = fetch("source.tar.gz", SOURCE_SHA, ["gh", "api", f"repos/reMarkable/qtwebapp/tarball/{COMMIT}"])
    sdk = fetch("sdk.sh", SDK_SHA, ["curl", "-fsSL", "--retry", "3", SDK])
    if args.test_upload:
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            build(Path(tmp) / "build", source, sdk, args.test_upload, asset)
        return
    results = Path(tempfile.mkdtemp(prefix="layout-" if args.check_stock_elf else "run-", dir=CACHE))
    print(f"Local controls: {results}", flush=True)
    first, second = results / "first", results / "second"
    build(first, source, sdk, check_stock_elf=args.check_stock_elf)
    build(second, source, sdk, check_stock_elf=args.check_stock_elf)
    compare(first, second)
    if args.check_stock_elf:
        inspect(image, first, check_stock_elf=True)
        print("Exact stock ELF match. No guest ran; deployment remains untested.")
        return
    stock_maps(checkout)
    inspect(image, first)
    print("Control checks passed. Exact source, full type layouts and replacement remain unproven.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"QtWebApp control failed: {error}") from error
