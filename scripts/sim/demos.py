"""Stage the local samples and extensions for each disposable demo."""

import json
from pathlib import Path
import shutil
import subprocess

from . import GUEST, ROOT, files


def stock(work):
    samples = work / "samples"
    (samples / "Books").mkdir(parents=True)
    shutil.copyfile(ROOT / "device-files/SampleEPUB.epub", samples / "Reference.epub")
    files.populate(samples, work / "home")


def native(work, *, offline=None, reference_only=False):
    home = work / "home"
    user = home / "root"
    user.mkdir(parents=True)
    reference = ROOT / "device-files/SampleEPUB.epub"
    if offline:
        # Rendering control only. Populate an empty tree before the guest exists.
        samples = work / "samples"
        samples.mkdir()
        shutil.copyfile(reference, samples / reference.name)
        shutil.copyfile(offline, samples / "Converted.epub")
        files.populate(samples, home)
        return

    native = files.stage_native(home, reference_only=reference_only)
    (native / ".disposable").touch()
    if not reference_only:
        seeded = set()
        for path in (reference, ROOT / "device-files/SampleFB2.fb2"):
            digest = files.stage_seed(home, path, Path(path.name), seeded, "demo")
            (native / f"demo{path.suffix}.sha256").write_text(digest + "\n")


ARCHIVES = {
    "aarch64": [
        ("xovi-aarch64.tar.gz", files.ASSETS["xovi-aarch64.tar.gz"]),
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
    template = (GUEST / "fb2-open.qmd").read_text()
    return template.replace("__FB2_IDS__", json.dumps(books))


def koreader(work, name):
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
    entries = files.populate(samples, home, koreader=True)
    books = [key for key, path in entries.items() if path.endswith(".fb2")]
    print("FB2 UUIDs:", *books)
    arch = "aarch64" if name == "paperpro" else "arm32"
    xovi, appload, reader = (files.checked_asset(*asset) for asset in ARCHIVES[arch])
    user = home / "root"
    subprocess.run(["tar", "-xzf", xovi, "-C", user], check=True)
    base = user / "xovi"
    (base / ".fb2-simulator").touch()
    shutil.copyfile(GUEST / "fb2-guest.sh", user / "fb2-guest.sh")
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
