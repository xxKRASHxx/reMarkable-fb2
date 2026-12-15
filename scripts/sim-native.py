"""Boot a disposable Paper Pro for native EPUB import with local web access."""

import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile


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
        print(f"Temporary guest: {work}", flush=True)
        STAGE["launch_web"](work, command, mode="stock" if args.offline else "native",
                            headless=args.headless)


if __name__ == "__main__":
    main()
