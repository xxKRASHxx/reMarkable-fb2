"""Stage My files on a stopped simulator or a disposable Paper Pro."""

import argparse
from datetime import datetime
import errno
import filecmp
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from xml.etree import ElementTree
import zipfile
import zlib


SOURCE = Path(__file__).resolve().parents[1] / "device-files"
SCRIPTS = Path(__file__).resolve().parent
FORMATS = {".pdf", ".epub"}
LIBRARY = Path("/root/.local/share/remarkable/xochitl")
PRIVATE = Path("/root/.local/share/remarkable-fb2")
NATIVE = Path("/root/native")
ASSETS = {
    "xovi-aarch64.tar.gz": "32d64d1262ddc984e3235c7d0340a398fe6d5b3efa6a979865f5977b32630d27",
    "librarian-aarch64.so": "40c07675f03dd0c83825c46d311be0c54c71bd3e61bca51657e992033f1a0237",
    "jq-linux-arm64": "6bc62f25981328edd3cfcfe6fe51b073f2d7e7710d7ef7fcdac28d4e384fc3d4",
}
QEMU_IMG = Path("qemu/build/qemu-img")


def identifier(relative, digest=""):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "device-files/" + relative.as_posix() + digest))


# Only this bundled fixture is eligible, never an arbitrary local FB2 or a
# same-named file with different bytes. This is the old populate() identity.
DEMO = Path("SampleFB2.fb2")
DEMO_SHA = "1c8aea240cac775ae71e61ccf6c579730ef73b7898890793fef0d83e0dbb6f39"
LEGACY_ID = identifier(DEMO, ":" + DEMO_SHA)


def metadata(data):
    def unique(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("ambiguous metadata")
        return fields

    return json.loads(data, object_pairs_hook=unique)


def active_seed(data):
    try:
        doc = metadata(data)
        return (doc["type"] == "DocumentType" and doc["parent"] != "trash"
                and doc.get("deleted", False) is False)
    except (KeyError, ValueError, TypeError):
        return False


def intact_demo_epub(data, raw):
    """The receipt hashes the FB2, not the nondeterministic ZIP output."""
    def text(node):
        return " ".join(" ".join(node.itertext()).split())

    with zipfile.ZipFile(io.BytesIO(data)) as book:
        names = book.namelist()
        if (not names or len(names) > 128 or len(set(names)) != len(names)
                or sum(item.file_size for item in book.infolist()) > 4 * 1024 * 1024
                or names[0] != "mimetype" or book.getinfo("mimetype").compress_type != 0
                or book.read("mimetype") != b"application/epub+zip" or book.testzip()):
            return False
        container = ElementTree.fromstring(book.read("META-INF/container.xml"))
        opf = container.find(".//{*}rootfile").attrib["full-path"]
        package = ElementTree.fromstring(book.read(opf))
        manifest = {item.attrib["id"]: item.attrib["href"]
                    for item in package.findall("{*}manifest/{*}item")}
        spine = [manifest[item.attrib["idref"]] for item in package.findall("{*}spine/{*}itemref")]
        chapters = ElementTree.fromstring(raw).findall("{*}body/{*}section")
        if (package.findtext("{*}metadata/{*}title") != "The Tide Post"
                or not len(set(spine)) == len(spine) == len(chapters) == 5):
            return False
        for chapter, href in zip(chapters, spine):
            page = ElementTree.fromstring(book.read(str(Path(opf).parent / href)))
            if text(page.find("{*}body")) != text(chapter):
                return False
        return True


def verified_legacy_demo(inspect):
    """Return pristine legacy metadata only on complete, unambiguous evidence."""
    archive = PRIVATE / "library"

    def names(folder):
        listing = inspect(f"ls -p {folder}").decode().strip().splitlines()
        result = {line.split("/")[5] for line in listing}
        if not {".", ".."} <= result:
            raise ValueError("unavailable directory")
        return result

    def read(path, kind=b"regular"):
        info = inspect(f"stat {path}")
        size = re.search(rb"\bSize:\s+(\d+)", info)
        if (b"Type: " + kind + b" " not in info or not re.search(rb"\bLinks:\s+1\s", info)
                or not size or not 0 < int(size[1]) <= 2 * 1024 * 1024):
            raise ValueError(f"unexpected file: {path}")
        data = inspect(f"cat {path}")
        if len(data) != int(size[1]):
            raise ValueError("incomplete read")
        return data

    try:
        # No ink directory, page data, caches, tombstone or other sidecars.
        native = names(LIBRARY)
        if {n for n in native if n.startswith(LEGACY_ID)} != {
                f"{LEGACY_ID}.{suffix}" for suffix in ("fb2", "metadata", "content")}:
            return None
        raw = read(LIBRARY / f"{LEGACY_ID}.fb2")
        meta = metadata(read(LIBRARY / f"{LEGACY_ID}.metadata"))
        stamp = meta["lastModified"]
        if (hashlib.sha256(raw).hexdigest() != DEMO_SHA or not re.fullmatch(r"[0-9]{13}", stamp)
                or meta != {"visibleName": DEMO.name, "parent": "", "type": "DocumentType",
                            "lastModified": stamp, "version": 1, "deleted": False, "pinned": False}
                or meta["deleted"] is not False or meta["pinned"] is not False
                or type(meta["version"]) is not int
                or metadata(read(LIBRARY / f"{LEGACY_ID}.content")) != {"fileType": "fb2"}):
            return None

        receipts = []
        for name in names(archive):
            if name.endswith(".metadata"):
                uid = name.removesuffix(".metadata")
                if str(uuid.UUID(uid)) != uid:
                    return None
                receipt = metadata(read(archive / name))
                if receipt["sha256"] == DEMO_SHA:
                    receipts.append((uid, receipt))
        if len(receipts) != 1:
            return None
        uid, receipt = receipts[0]
        if (uid == LEGACY_ID or f"{uid}.tombstone" in native
                or receipt != {"originalName": DEMO.name, "originalFormat": "fb2",
                               "targetFormat": "epub", "source": "demo", "sha256": DEMO_SHA,
                               "importedAt": receipt["importedAt"]}
                or DEMO_SHA in names(PRIVATE / "jobs")
                or read(archive / f"{uid}.fb2") != raw
                or read(archive / f"{uid}.epub", b"symlink") !=
                f"../../remarkable/xochitl/{uid}.epub".encode()):
            return None
        datetime.strptime(receipt["importedAt"], "%Y-%m-%dT%H:%M:%SZ")
        doc = metadata(read(LIBRARY / f"{uid}.metadata"))
        content = metadata(read(LIBRARY / f"{uid}.content"))
        if (doc["type"] == "DocumentType" and doc["parent"] == "" and doc["visibleName"] == "The Tide Post"
                and doc.get("deleted", False) is False and content["fileType"] == "epub"
                and intact_demo_epub(read(LIBRARY / f"{uid}.epub"), raw)):
            return meta
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, RuntimeError,
            subprocess.CalledProcessError, ElementTree.ParseError, zipfile.BadZipFile, zlib.error):
        # Missing evidence is not permission to change any library entry.
        pass
    return None


def backup_for_retirement(disk):
    # A first-install backup can predate the import and subsequent annotations.
    backup = disk.with_name(f"disk.before-fb2-retirement-{time.time_ns()}.qcow2")
    os.link(disk, backup)
    print(f"Backed up stopped disk: {backup}")


def native_available(required=False, reference_only=False):
    files = [SCRIPTS.parent / "target" / name for name in ASSETS]
    if not reference_only:
        files.extend(SCRIPTS.parent / "dist" / name for name in ("fb2d", "fb2-convert"))
    missing = [p.name for p in files if not p.is_file()]
    if missing:
        message = f"Native FB2 unavailable (missing {', '.join(missing)}); see docs/simulator.md"
        if required:
            raise FileNotFoundError(message)
        print(f"{message}. Using stock PDF/EPUB only.", file=sys.stderr)
        return False
    return True


def check_assets():
    target = SCRIPTS.parent / "target"
    for name, expected in ASSETS.items():
        if hashlib.sha256((target / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Wrong SHA-256 for {name}")
    return target


def stage_native(home, *, reference_only=False):
    """Keep this pinned plugin set isolated from any existing guest XOVI tree."""
    native_available(required=True, reference_only=reference_only)
    target = check_assets()
    native = home / NATIVE.relative_to("/")
    extensions = native / "extensions.d"
    extensions.mkdir(parents=True)
    (native / "exthome").mkdir()
    with tarfile.open(target / "xovi-aarch64.tar.gz") as archive:
        for member, dest in [
            ("xovi/xovi.so", native / "xovi.so"),
            ("xovi/inactive-extensions/xovi-message-broker.so", extensions / "xovi-message-broker.so"),
        ]:
            with archive.extractfile(member) as src, dest.open("wb") as out:
                shutil.copyfileobj(src, out)
    shutil.copyfile(target / "librarian-aarch64.so", extensions / "librarian-aarch64.so")
    shutil.copyfile(target / "jq-linux-arm64", native / "jq")
    for name in ("native-guest.sh", "native-folder.jq"):
        shutil.copyfile(SCRIPTS / name, native / name)
    shutil.copyfile(SCRIPTS / "native-register.sh", native / "librarian.sh")
    shutil.copyfile(SCRIPTS / "sim-register.sh", native / "native-register.sh")
    (native / ".simulator").touch()
    if reference_only:
        (native / ".reference-only").touch()
        shutil.copyfile(SOURCE / "SampleEPUB.epub", native / "SampleEPUB.epub")
    else:
        for name in ("fb2d", "fb2-convert"):
            shutil.copyfile(SCRIPTS.parent / "dist" / name, native / name)
        (native / ".fb2-enabled").touch()
        private = home / PRIVATE.relative_to("/")
        for folder in (private, private / "staging", private / "inbox"):
            folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    for file in native.iterdir():
        if file.is_file() and (file.suffix == ".sh" or file.name in ("jq", "fb2d", "fb2-convert")):
            file.chmod(0o755)
    return native


def stage_seed(home, path, relative, seeded, source="local"):
    """Build a closed submission. The guest publishes it by rename after boot."""
    if any("\\" in part or any(ord(c) < 32 or ord(c) == 127 for c in part)
           for part in relative.parts):
        raise ValueError(f"Invalid sample path: {relative!r}")
    destination = "/".join(relative.parts[:-1])
    if re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", destination):
        raise ValueError(f"Ambiguous UUID-shaped folder name: {destination}")
    staging = home / PRIVATE.relative_to("/") / "staging"
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=staging) as tmp:
        directory = Path(tmp)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
            info = os.fstat(src.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or not 0 < info.st_size <= 64 * 1024 * 1024):
                raise ValueError(f"Invalid sample file: {relative}")
            with (directory / "payload").open("xb") as out:
                remaining = info.st_size
                while remaining:
                    block = src.read(min(remaining, 1024 * 1024))
                    if not block:
                        raise ValueError(f"Truncated sample: {relative}")
                    digest.update(block)
                    out.write(block)
                    remaining -= len(block)
                if src.read(1) or os.fstat(src.fileno()).st_mtime_ns != info.st_mtime_ns:
                    raise ValueError(f"Sample changed while copying: {relative}")
        key = digest.hexdigest()
        if key in seeded:
            return key
        metadata = {"originalName": relative.name, "source": source, "destination": destination}
        (directory / "metadata.json").write_text(json.dumps(metadata))
        for file in directory.iterdir():
            file.chmod(0o600)
        directory.rename(staging / f"seed-{key}")
        seeded.add(key)
        print(f"Queued for native import: {relative}")
        return key


def populate(source, home, *, koreader=False, seeded=None):
    library = home / LIBRARY.relative_to("/")
    library.mkdir(parents=True)
    entries = {}
    modified = str(time.time_ns() // 1_000_000)
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if path.is_symlink() or any(part.startswith(".") for part in relative.parts):
            continue
        folder = path.is_dir()
        suffix = path.suffix.lower()
        if not folder:
            if not path.is_file():
                continue
            if seeded is not None and suffix in FORMATS | {".fb2", ".rmdoc"}:
                origin = "demo" if relative.as_posix() in {
                    "SampleFB2.fb2", "SamplePDF.pdf", "SampleEPUB.epub"
                } else "local"
                stage_seed(home, path, relative, seeded, origin)
                continue
            if suffix not in FORMATS and not (koreader and suffix == ".fb2"):
                continue

        # A replacement gets a fresh reader cache; an unchanged book keeps its notes.
        digest = ""
        if not folder:
            checksum = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    checksum.update(block)
            digest = ":" + checksum.hexdigest()
        entry = library / identifier(relative, digest)
        entries[entry.name] = relative.as_posix()
        metadata = {
            "visibleName": path.name,
            "parent": identifier(relative.parent) if relative.parent.parts else "",
            "type": "CollectionType" if folder else "DocumentType",
            "lastModified": modified, "version": 1, "deleted": False, "pinned": False,
        }
        content = {}
        if not folder:
            shutil.copyfile(path, entry.with_suffix(suffix))
            content["fileType"] = suffix[1:]
        entry.with_suffix(".content").write_text(json.dumps(content))
        entry.with_suffix(".metadata").write_text(json.dumps(metadata))
        print(f"My files/{relative}")
    return entries


def home_partition(disk):
    """Paper Pro uses GPT; rM2 uses MBR p4 and rM1 uses logical p7."""
    with disk.open("rb") as stream:
        mbr = stream.read(512)
        header = stream.read(512)
        if mbr[510:] != b"\x55\xaa":
            raise ValueError("Invalid simulator partition table")
        if header.startswith(b"EFI PART"):
            sector, count, stride = struct.unpack_from("<QII", header, 72)
            stream.seek(sector * 512)
            for _ in range(count):
                entry = stream.read(stride)
                if entry[56:128].decode("utf-16-le").rstrip("\0") == "home":
                    start, end = struct.unpack_from("<QQ", entry, 32)
                    size = end - start + 1
                    break
            else:
                raise ValueError("Missing GPT home partition")
        else:
            start, size = struct.unpack_from("<II", mbr, 502)
            if mbr[498] in (0x05, 0x0F):
                base = start
                for number in (5, 6, 7):
                    stream.seek(start * 512)
                    ebr = stream.read(512)
                    if ebr[510:] != b"\x55\xaa":
                        raise ValueError("Invalid extended partition table")
                    if number == 7:
                        delta, size = struct.unpack_from("<II", ebr, 454)
                        start += delta
                    else:
                        start = base + struct.unpack_from("<I", ebr, 470)[0]
        if start and size > 0 and (start + size) * 512 <= disk.stat().st_size:
            stream.seek(start * 512 + 1024)
            sb = stream.read(136)
            if sb[56:58] == b"\x53\xef" and sb[120:136].rstrip(b"\0") == b"home":
                return start * 512, size * 512
    raise ValueError("Missing or invalid ext4 home partition")


def sparse_copy(src, dst, start, offset, length):
    """Copy allocated ranges only: the Paper Pro home partition spans 61 GiB."""
    end = start + length
    pos = start
    with src.open("rb", buffering=0) as reader, dst.open("r+b") as writer:
        while pos < end:
            try:
                data = reader.seek(pos, os.SEEK_DATA)
            except OSError as exc:
                if exc.errno == errno.ENXIO:
                    break
                raise
            if data >= end:
                break
            pos = min(reader.seek(data, os.SEEK_HOLE), end)
            reader.seek(data)
            writer.seek(offset + data - start)
            while reader.tell() < pos:
                chunk = reader.read(min(4 * 1024 * 1024, pos - reader.tell()))
                if not chunk:
                    raise EOFError(src)
                writer.write(chunk)


def update_home(work, image, debugfs, native, *, backup=None):
    """Only manage IDs imported by this script. Never rebuild an existing library."""
    staged = work / "staged"
    library = staged / LIBRARY.relative_to("/")
    commands = []
    verify = {}

    def inspect(command):
        return subprocess.check_output([debugfs, "-R", command, image],
                                       stderr=subprocess.DEVNULL, cwd=work)

    def exists(path):
        return b"Inode:" in inspect(f"stat {path}")

    def matches(target, host):
        # Do not buffer a large book (twice) in memory.
        dumped = work / "readback"
        dumped.unlink(missing_ok=True)
        inspect(f"dump {target} readback")
        return dumped.is_file() and filecmp.cmp(dumped, host, shallow=False)

    def write(target, host, mode="0100644"):
        if exists(target):
            commands.append(f"rm {target}")
        commands.extend([f"write {host.relative_to(work)} {target}",
                         f"set_inode_field {target} mode {mode}",
                         f"set_inode_field {target} uid 0",
                         f"set_inode_field {target} gid 0"])
        verify[target] = host

    manifest = "/.device-files.json"
    previous = metadata(inspect(f"cat {manifest}")) if exists(manifest) else {}
    seed_manifest = "/.fb2-seeds.json"
    seeded = None
    if native:
        if exists(NATIVE) and not exists(NATIVE / ".simulator"):
            raise ValueError(f"Refusing to overwrite unmanaged {NATIVE}")
        stage_native(staged)
        seeds = json.loads(inspect(f"cat {seed_manifest}")) if exists(seed_manifest) else []
        if not isinstance(seeds, list) or any(not re.fullmatch("[a-f0-9]{64}", k) for k in seeds):
            raise ValueError("Invalid simulator seed history")
        seeded = set(seeds)
    elif exists(NATIVE / ".fb2-enabled"):
        raise ValueError("Native simulator already installed; restore missing assets before updating")

    entries = populate(SOURCE, staged, seeded=seeded)
    if native:
        # Don't resurrect a removed sample on the first private inbox upgrade.
        pending = seeded - set(seeds)
        for key, old_path in previous.items():
            path = Path(old_path)
            if path.suffix.lower() not in FORMATS | {".fb2"}:
                continue
            for digest in pending.copy():
                if identifier(path, ":" + digest) != key:
                    continue
                meta = LIBRARY / f"{key}.metadata"
                if (not exists(meta) or exists(LIBRARY / f"{key}.tombstone")
                        or not active_seed(inspect(f"cat {meta}"))):
                    shutil.rmtree(staged / PRIVATE.relative_to("/") / "staging" / f"seed-{digest}")
                    pending.remove(digest)
        if sorted(seeded) != seeds:
            index = work / "seeds.json"
            index.write_text(json.dumps(sorted(seeded)))
            write(seed_manifest, index, "0100600")

    # Only fixed installer paths, UUIDs and seed hashes reach debugfs, not
    # filenames supplied by producers. It operates on the scratch image only.
    for host in sorted(staged.rglob("*")):
        target = Path("/") / host.relative_to(staged)
        if LIBRARY in target.parents:
            continue
        if host.is_dir():
            if exists(target):
                if b"Type: directory" not in inspect(f"stat {target}"):
                    raise ValueError(f"Not a directory: {target}")
                if target.name.startswith("seed-"):
                    raise ValueError(f"Unresolved staged submission: {target}")
            else:
                commands.extend([f"mkdir {target}", f"set_inode_field {target} mode 040700"])
        elif not exists(target) or not matches(target, host):
            mode = "0100700" if host.stat().st_mode & 0o100 else "0100600"
            write(target, host, mode)

    for key in previous.keys() - entries.keys():
        # Registration happens at boot. Preserve the old manifest until a
        # later stopped refresh can verify the replacement and make a backup.
        if (native and backup is not None and key == LEGACY_ID and previous[key] == DEMO.name
                and DEMO_SHA in seeds):
            pristine = verified_legacy_demo(inspect)
            if pristine is not None:
                backup()
                pristine["parent"] = "trash"
                archived = work / f"{key}.metadata"
                archived.write_text(json.dumps(pristine))
                write(LIBRARY / archived.name, archived)
                print("Moved pristine legacy SampleFB2 Notebook to Trash on the scratch image")
                continue
        if native or Path(previous[key]).suffix.lower() == ".fb2":
            entries[key] = previous[key]
            continue
        # Keep annotations and old versions recoverable in the tablet's Trash.
        meta = LIBRARY / f"{uuid.UUID(key)}.metadata"
        if exists(meta):
            doc = json.loads(inspect(f"cat {meta}"))
            if doc["type"] == "CollectionType":
                # A user may have added their own books to this folder.
                continue
            doc["parent"] = "trash"
            archived = work / meta.name
            archived.write_text(json.dumps(doc))
            write(meta, archived)

    for host in library.iterdir():
        target = LIBRARY / host.name
        if native and (host.stem in previous or exists(LIBRARY / f"{host.stem}.tombstone")):
            continue
        if exists(target):
            if host.suffix in (".metadata", ".content"):
                current = json.loads(inspect(f"cat {target}"))
                expected = json.loads(host.read_text())
                fields = ("parent", "visibleName", "deleted", "type")
                if host.suffix == ".content":
                    fields = expected.keys()
                if all(current.get(k, False) == expected[k] for k in fields):
                    continue
                current.update({k: expected[k] for k in fields})
                host.write_text(json.dumps(current))
            elif matches(target, host):
                continue
        write(target, host)
    if entries != previous:
        index = work / "index.json"
        index.write_text(json.dumps(entries))
        write(manifest, index)
    # Keep the relay outside the library, and avoid rewriting unchanged disks.
    guest = work / ".sim-web.sh"
    shutil.copyfile(SCRIPTS / "web-guest.sh", guest)
    if not exists("/.sim-web.sh") or not matches("/.sim-web.sh", guest):
        write("/.sim-web.sh", guest, "0100700")
    if not commands:
        return False
    subprocess.run([debugfs, "-w", "-f", "-", image], cwd=work, check=True,
                   input="\n".join(commands) + "\n", text=True, stdout=subprocess.DEVNULL)
    # debugfs can exit successfully even after a failed command.
    for target, host in verify.items():
        if not matches(target, host):
            raise ValueError(f"Failed to install {target}")
    return True


def check_home_copy(image, fsck, debugfs):
    """Recover an unclean shutdown on the scratch image, never on the live disk."""
    def check(flags):
        return subprocess.run([fsck, flags, image], env={**os.environ, "LC_ALL": "C"},
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    result = check("-pf")
    if result.returncode in (0, 1):
        return
    # The old partial-disk installer could leave fb2d sharing blocks with a
    # crash dump. Accept a clone only if both files survive byte for byte.
    error = "Home filesystem needs repair; saved simulator was not changed"
    dump = re.search(r"/root/[a-f0-9-]+\.dmp ", result.stdout)
    if not (result.returncode == 4 and dump and "File /fb2d " in result.stdout
            and "2 inodes containing multiply-claimed blocks" in result.stdout):
        sys.exit(result.stdout + error)

    def affected_files():
        return [subprocess.check_output([debugfs, "-R", f"cat {path}", image],
                                        stderr=subprocess.DEVNULL)
                for path in ("/fb2d", dump.group().strip())]

    before = affected_files()
    result = check("-fy")
    prompts = [line for line in result.stdout.splitlines() if "?" in line]
    if (result.returncode != 1 or not all(before) or affected_files() != before
            or prompts.count("Clone multiply-claimed blocks? yes") != 1
            or set(prompts) - {"Clone multiply-claimed blocks? yes", "Fix? yes"}):
        sys.exit(result.stdout + error)
    print("Separated legacy fb2d and crash dump blocks on the verified copy")


def sync(name, native):
    # Use the same e2fsprogs discovery as the pinned emulator, including Homebrew.
    sys.path.insert(0, str(Path.cwd()))
    from eink_emulator.images.common import find_tool
    from eink_emulator.storage import open_files, storage_lock

    disk = Path("machines") / name / "disk.qcow2"
    if disk.is_symlink() or not disk.is_file():
        sys.exit(f"Expected a stopped simulator disk at {disk}")
    debugfs = find_tool("debugfs")
    fsck = find_tool("e2fsck")
    with storage_lock(), tempfile.TemporaryDirectory(dir=disk.parent) as tmp:
        if open_files([disk.resolve()]):
            sys.exit(f"Close the running {name} simulator before copying device-files/")
        before = disk.stat()
        info = json.loads(subprocess.check_output([QEMU_IMG, "info", "--output=json", disk]))
        if info.get("snapshots"):
            sys.exit("Cannot update a simulator with internal snapshots")
        work = Path(tmp).resolve()
        raw = work / "disk.raw"
        home = work / "home.img"
        subprocess.run([QEMU_IMG, "convert", "-f", "qcow2", "-O", "raw", disk, raw], check=True)
        offset, length = home_partition(raw)
        with home.open("wb") as stream:
            stream.truncate(length)
        sparse_copy(raw, home, offset, 0, length)
        check_home_copy(home, fsck, debugfs)
        if not update_home(work, home, debugfs, native, backup=lambda: backup_for_retirement(disk)):
            print(f"{name}: My files is up to date")
            return
        subprocess.run([fsck, "-fn", home], check=True)
        sparse_copy(home, raw, 0, offset, length)
        replacement = work / "disk.qcow2"
        backing = []
        if "full-backing-filename" in info:
            backing = ["-b", Path(info["full-backing-filename"]).resolve(), "-F", "qcow2"]
        subprocess.run([QEMU_IMG, "convert", "-f", "raw", "-O", "qcow2",
                        *backing, raw, replacement], check=True)
        subprocess.run([QEMU_IMG, "check", "-q", replacement], check=True)
        after = disk.stat()
        if (open_files([disk.resolve()]) or before.st_ino != after.st_ino
                or before.st_mtime_ns != after.st_mtime_ns):
            sys.exit("Disk changed during import; close the simulator and retry")
        backup = disk.with_name("disk.before-device-files.qcow2")
        if not backup.exists():
            os.link(disk, backup)
        replacement.replace(disk)
        print(f"{name}: updated My files")


def temporary_command(work, mke2fs, name="paperpro"):
    """Build a throwaway disk from the staged home tree and return its QEMU command."""
    shutil.copyfile(SCRIPTS / "web-guest.sh", work / "home/.sim-web.sh")
    # Only use the immutable firmware base. Never open the saved disk for writing.
    machine = json.loads((Path("machines") / name / "machine.json").read_text())
    disk = work / "session.raw"
    subprocess.run(["qemu/build/qemu-img", "convert", "-f", "qcow2", "-O", "raw",
                    machine["base"], disk], check=True)
    offset, length = home_partition(disk)
    # Match the emulator's ext4 feature set. Bound the filesystem to home so
    # mke2fs cannot overwrite the backup GPT at the end of the sparse disk.
    subprocess.run([
        mke2fs, "-q", "-F", "-t", "ext4", "-b", "4096", "-L", "home",
        "-O", "none,has_journal,filetype,extents,sparse_super,large_file,uninit_bg,dir_nlink,extra_isize",
        "-E", f"offset={offset}", "-d", work / "home", disk, str(length // 4096),
    ], check=True)

    # Reuse the pinned emulator's firmware, board, console and display options.
    command = shlex.split(subprocess.check_output(
        ["./eink", "run", name, "--dry-run"], text=True))
    command[command.index("-name") + 1] = "device-files"
    drives = [i + 1 for i, arg in enumerate(command) if arg == "-drive"]
    if len(drives) != 1 or "disk.qcow2" not in command[drives[0]]:
        raise ValueError("Unexpected emulator disk arguments")
    index = {"paperpro": 0, "remarkable1": 1, "remarkable2": 2}[name]
    command[drives[0]] = f"file={str(disk).replace(',', ',,')},if=sd,index={index},format=raw"
    if sys.platform == "darwin":
        command[command.index("-display") + 1] = "cocoa,show-cursor=on,zoom-to-fit=on"
    return [*command, "-qmp", f"unix:{work / 'qmp.sock'},server=on,wait=off"]


def launch_web(work, command, **options):
    runpy.run_path(str(SCRIPTS / "sim-web.py"))["launch_web"](work, command, **options)


def launch(work, mke2fs):
    home = work / "home"
    native = native_available()
    if native:
        (stage_native(home) / ".disposable").touch()
    populate(SOURCE, home, seeded=set() if native else None)
    command = temporary_command(work, mke2fs)
    print(f"Temporary Paper Pro, QMP: {work / 'qmp.sock'}")
    launch_web(work, command)


if __name__ == "__main__":
    if not SOURCE.is_dir():
        sys.exit(f"Missing sample directory: {SOURCE}")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("machine", nargs="?", choices=["paperpro", "remarkable1", "remarkable2"])
    parser.add_argument("--require-native", action="store_true")
    parser.add_argument("--check-assets", action="store_true")
    parser.add_argument("--temporary", metavar="MKE2FS")
    args = parser.parse_args()
    if args.check_assets:
        check_assets()
    elif args.temporary:
        with tempfile.TemporaryDirectory(prefix="device-files-", dir=Path.cwd().parent) as tmp:
            launch(Path(tmp), args.temporary)
    elif args.machine:
        if args.require_native and args.machine != "paperpro":
            parser.error("Native import requires Paper Pro")
        sync(args.machine, args.machine == "paperpro" and native_available(args.require_native))
    else:
        parser.error("Specify a saved machine or --temporary")
