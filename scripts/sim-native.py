"""Boot a disposable Paper Pro for native EPUB import with local web access."""

import argparse
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
STAGE = runpy.run_path(str(ROOT / "scripts/device-files.py"))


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

    native = STAGE["stage_native"](home, reference_only=args.reference_only)
    (native / ".disposable").touch()
    if not args.reference_only:
        seeded = set()
        for path in (reference, ROOT / "device-files/SampleFB2.fb2"):
            digest = STAGE["stage_seed"](home, path, Path(path.name), seeded, "demo")
            (native / f"demo{path.suffix}.sha256").write_text(digest + "\n")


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
