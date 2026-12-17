"""Launch a prepared simulator. Use scripts/simulator.sh for host setup."""

import argparse
from pathlib import Path
import shutil
import tempfile

from . import GUEST, SOURCE, demos, emulator, files, web


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    native = commands.add_parser("native", help="test EPUB import on a disposable Paper Pro")
    mode = native.add_mutually_exclusive_group()
    mode.add_argument("--reference-only", action="store_true", help="test live import without Rust")
    mode.add_argument("--offline", type=Path, metavar="EPUB",
                      help="stage a converted EPUB beside the reference before boot, no extensions")
    relay = commands.add_parser("web", help="open the USB web interface")
    relay.add_argument("--port", type=int)
    relay.add_argument("--saved", choices=emulator.MODELS)
    koreader = commands.add_parser("koreader", help="test a disposable KOReader handoff")
    koreader.add_argument("name", choices=emulator.MODELS)
    for demo in (native, relay, koreader):
        demo.add_argument("--headless", action="store_true")
    commands.add_parser("files", help="open a disposable Paper Pro with device-files/")
    commands.add_parser("prepare", help="prepare the Paper Pro base without a saved machine")
    commands.add_parser("check-assets", help="verify the pinned native assets")
    sync = commands.add_parser("sync", help="refresh device-files/ on a stopped saved machine")
    sync.add_argument("name", choices=emulator.MODELS)
    sync.add_argument("--require-native", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "sync" and args.require_native and args.name != "paperpro":
        parser.error("Native import requires Paper Pro")
    return args


def launch(checkout, work, args):
    mode = "stock"
    require_fb2 = False
    if args.action == "web" and args.saved:
        command = emulator.saved_command(checkout, work, args.saved, headless=args.headless)
    else:
        home = work / "home"
        if args.action == "native":
            demos.native(work, offline=args.offline, reference_only=args.reference_only)
            mode = "stock" if args.offline else "native"
            require_fb2 = not args.offline and not args.reference_only
        elif args.action == "koreader":
            demos.koreader(work, args.name)
            mode = "koreader"
        elif args.action == "web":
            demos.stock(work)
        elif args.action == "files":
            native = files.native_available()
            if native:
                (files.stage_native(home) / ".disposable").touch()
            files.populate(SOURCE, home, seeded=set() if native else None)
        shutil.copyfile(GUEST / "web-guest.sh", home / ".sim-web.sh")
        command = emulator.disposable_command(work, getattr(args, "name", "paperpro"),
                                               headless=getattr(args, "headless", False))
        if args.action == "files":
            print(f"Temporary Paper Pro, QMP: {work / 'qmp.sock'}")
        else:
            label = "Disposable" if args.action == "web" else "Temporary"
            print(f"{label} guest: {work}", flush=True)
    web.launch_web(work, command, mode=mode, port=getattr(args, "port", None), require_fb2=require_fb2)


def main(argv=None):
    args = parse_args(argv)
    if args.action == "check-assets":
        files.check_assets()
        return
    checkout = emulator.checkout()
    if args.action == "prepare":
        emulator.prepare()
        return
    if args.action in ("sync", "files") and not SOURCE.is_dir():
        raise SystemExit(f"Missing sample directory: {SOURCE}")
    if args.action == "sync":
        native = args.name == "paperpro" and files.native_available(required=args.require_native)
        files.sync(checkout, args.name, native)
        return
    prefix = {"files": "device-files", "koreader": "fb2"}.get(args.action, args.action)
    with tempfile.TemporaryDirectory(dir=checkout.parent, prefix=f"{prefix}-") as tmp:
        launch(checkout, Path(tmp), args)


if __name__ == "__main__":
    main()
