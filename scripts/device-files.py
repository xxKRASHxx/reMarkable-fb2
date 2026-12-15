"""Stage My files on a stopped simulator or a disposable Paper Pro."""

import argparse
import errno
import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid


SOURCE = Path(__file__).resolve().parents[1] / "device-files"
SCRIPTS = Path(__file__).resolve().parent
FORMATS = {".pdf", ".epub", ".fb2"}
LIBRARY = Path("/root/.local/share/remarkable/xochitl")
QEMU_IMG = Path("qemu/build/qemu-img")


def identifier(relative, digest=""):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "device-files/" + relative.as_posix() + digest))


def populate(source, home):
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
        if not folder and (suffix not in FORMATS or not path.is_file()):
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


def update_home(work, image, debugfs, binary):
    """Only manage IDs imported by this script. Never rebuild an existing library."""
    staged = work / "staged"
    entries = populate(SOURCE, staged)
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

    for folder in [*reversed(LIBRARY.parents), LIBRARY]:
        if folder != Path("/") and not exists(folder):
            commands.append(f"mkdir {folder}")

    manifest = "/.device-files.json"
    previous = json.loads(inspect(f"cat {manifest}")) if exists(manifest) else {}
    for key in previous.keys() - entries.keys():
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
    if binary:
        shutil.copyfile(binary, work / "fb2d")
        write("/fb2d", work / "fb2d", "0100755")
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


def sync(name, binary):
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
        if not update_home(work, home, debugfs, binary):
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
    populate(SOURCE, work / "home")
    command = temporary_command(work, mke2fs)
    print(f"Temporary Paper Pro, QMP: {work / 'qmp.sock'}")
    launch_web(work, command)


if __name__ == "__main__":
    if not SOURCE.is_dir():
        sys.exit(f"Missing sample directory: {SOURCE}")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("machine", nargs="?", choices=["paperpro", "remarkable1", "remarkable2"])
    parser.add_argument("--fb2d", type=Path)
    parser.add_argument("--temporary", metavar="MKE2FS")
    args = parser.parse_args()
    if args.temporary:
        with tempfile.TemporaryDirectory(prefix="device-files-", dir=Path.cwd().parent) as tmp:
            launch(Path(tmp), args.temporary)
    elif args.machine:
        sync(args.machine, args.fb2d)
    else:
        parser.error("Specify a saved machine or --temporary")
