"""Stage an offline FB2 handoff test. Never install into a saved machine."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
STAGE = runpy.run_path(str(ROOT / "scripts/device-files.py"))
ARCHIVES = {
    "aarch64": [
        ("xovi-aarch64.tar.gz", "32d64d1262ddc984e3235c7d0340a398fe6d5b3efa6a979865f5977b32630d27"),
        ("appload-aarch64.zip", "032e3f2c57a004aba4425894758e4b542c67590efd222e3b3d5141124c45e84d"),
        ("koreader-remarkable-aarch64-v2026.07.1.zip", "d1de77b7c6bad07875e12306481ca35d62470a6ceb414580aadf9eb79dba8cd7"),
    ],
    "arm32": [
        ("xovi-arm32.tar.gz", "9aa00537ad41e9be0c3151992bfc25106465318cf5bb4c41cf59b3ddd4866377"),
        ("appload-arm32.zip", "dd68c6816c121934da78f59eb497c215e5a9729200de0a8a5bcbeaa5d0aa068b"),
        ("koreader-remarkable-v2026.07.1.zip", "f3576f15956f4cdcb08df81ecd85236d68f63d2791209672aca12a7981668daa"),
    ],
}


def patch(books):
    template = (ROOT / "scripts/fb2-open.qmd").read_text()
    return template.replace("__FB2_IDS__", json.dumps(books))


def stage(work, name):
    home = work / "home"
    samples = work / "samples"
    samples.mkdir()
    for filename in ("SampleFB2.fb2", "SamplePDF.pdf", "SampleEPUB.epub"):
        shutil.copyfile(ROOT / "device-files" / filename, samples / filename)
    (samples / "Second.fb2").write_text(
        '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
        '<description><title-info><genre>prose</genre><author><nickname>Test</nickname>'
        '</author><book-title>Mountain Test</book-title><lang>en</lang></title-info>'
        '</description><body><section><title><p>Mountain Test</p></title>'
        '<p>Book two. Snow on the summit.</p></section></body></FictionBook>'
    )
    entries = STAGE["populate"](samples, home)
    books = [key for key, path in entries.items() if path.endswith(".fb2")]
    print("FB2 UUIDs:", *books)
    arch = "aarch64" if name == "paperpro" else "arm32"
    archives = []
    for filename, digest in ARCHIVES[arch]:
        path = ROOT / "target" / filename
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Wrong SHA-256 for {path}")
        archives.append(path)
    xovi, appload, reader = archives
    user = home / "root"
    subprocess.run(["tar", "-xzf", xovi, "-C", user], check=True)
    base = user / "xovi"
    (base / ".fb2-simulator").touch()
    shutil.copyfile(ROOT / "scripts/fb2-guest.sh", user / "fb2-guest.sh")
    (base / "exthome/qt-resource-rebuilder/fb2.qmd").write_text(patch(books))
    apps = base / "exthome/appload"
    apps.mkdir()
    subprocess.run(["unzip", "-qo", appload, "-d", work / "app"], check=True)
    shutil.copy2(work / "app/appload.so", base / "extensions.d")
    shutil.copytree(work / "app/shims", apps / "shims")
    subprocess.run(["unzip", "-qo", reader, "-d", apps], check=True)
    (apps / "koreader/koreader.sh").chmod(0o755)
    # Keep reading state outside Xochitl's document directory.
    (apps / "koreader/settings.reader.lua").write_text(
        'return { document_metadata_folder = "dir", language = "en_US" }\n'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=["paperpro", "remarkable1", "remarkable2"])
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    os.chdir(Path(os.getenv("REMARKABLE_FB2_STATE", "/var/tmp/remarkable-fb2")) / "eink-emulator")
    sys.path.insert(0, str(Path.cwd()))
    from eink_emulator.images.common import find_tool
    with tempfile.TemporaryDirectory(dir=Path.cwd().parent, prefix="fb2-") as tmp:
        work = Path(tmp)
        print(f"Temporary guest: {work}", flush=True)
        stage(work, args.name)
        command = STAGE["temporary_command"](work, find_tool("mke2fs"), args.name)
        if args.headless:
            command[command.index("-display") + 1] = "none"
            command[command.index("mon:stdio")] = (
                f"unix:{work}/console,server=on,wait=off,logfile={work}/console.log"
            )
        subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
