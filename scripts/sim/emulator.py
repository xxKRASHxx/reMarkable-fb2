"""Build a disposable disk directly from pinned firmware, or open a saved machine."""

import os
from pathlib import Path
import shlex
import struct
import subprocess
import sys

MODELS = {
    "paperpro": "remarkable-paper-pro",
    "remarkable1": "remarkable-1",
    "remarkable2": "remarkable-2",
}


def checkout():
    """Load emulator code only for commands using the prepared checkout."""
    state = Path(os.environ.get("REMARKABLE_FB2_STATE") or "/var/tmp/remarkable-fb2")
    directory = state.resolve() / "eink-emulator"
    if not (directory / "eink_emulator").is_dir():
        raise SystemExit(f"Missing emulator at {directory}. Run scripts/simulator.sh prepare.")
    sys.path.insert(0, str(directory))
    return directory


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


def firmware_base(model):
    from eink_emulator.bases import ensure_base
    from eink_emulator.catalogue import model_definition
    from eink_emulator.firmware import firmware_for
    from eink_emulator.images import image_builder

    definition = model_definition(model)
    base, _ = ensure_base(model, definition, firmware_for(model, definition),
                          image_builder(model, definition))
    return base, definition


def prepare():
    from eink_emulator.storage import storage_lock

    with storage_lock():
        base, _ = firmware_base(MODELS["paperpro"])
    print(f"Paper Pro firmware base ready: {base}")


def console_command(work, command, headless):
    command[command.index("mon:stdio")] = f"unix:{work}/serial,server=on,wait=off"
    if headless or sys.platform == "darwin":
        display = "none" if headless else "cocoa,show-cursor=on,zoom-to-fit=on"
        # Linux has no explicit display by default. macOS supplies Cocoa.
        if "-display" in command:
            command[command.index("-display") + 1] = display
        else:
            command.extend(["-display", display])
    return command


def saved_command(checkout, work, name, *, headless):
    command = shlex.split(subprocess.check_output(
        ["./eink", "run", name, "--dry-run"], cwd=checkout, text=True))
    return console_command(work, command, headless)


def disposable_command(work, name="paperpro", *, headless):
    from eink_emulator.images.common import find_tool
    from eink_emulator.launch import LaunchOptions, RuntimePaths, launch_command
    from eink_emulator.qemu import QEMU_IMG
    from eink_emulator.storage import Machine, storage_lock

    # No saved instance or machine manifest, even for a dry run. Use the pinned
    # launcher's board/boot options with a scratch raw drive and a fresh home.
    model = MODELS[name]
    with storage_lock():
        base, definition = firmware_base(model)
        disk = work / "session.raw"
        subprocess.run([QEMU_IMG, "convert", "-f", "qcow2", "-O", "raw", base, disk], check=True)
    offset, length = home_partition(disk)
    # Bound ext4 to home; do not overwrite the backup GPT on the sparse disk.
    subprocess.run([
        find_tool("mke2fs"), "-q", "-F", "-t", "ext4", "-b", "4096", "-L", "home",
        "-O", "none,has_journal,filetype,extents,sparse_super,large_file,uninit_bg,dir_nlink,extra_isize",
        "-E", f"offset={offset}", "-d", work / "home", disk, str(length // 4096),
    ], check=True)
    machine = Machine(work, model, base, None, None, "")
    # The pinned launcher's existence check requires a file named disk.qcow2.
    machine.disk.symlink_to(disk.name)
    command, _ = launch_command(machine, definition, runtime=RuntimePaths.for_machine(work),
                                options=LaunchOptions())
    if command.count("-drive") != 1 or "disk.qcow2" not in command[command.index("-drive") + 1]:
        raise ValueError("Unexpected emulator drive configuration")
    index = definition["drive_index"]
    command[command.index("-drive") + 1] = f"file={str(disk).replace(',', ',,')},if=sd,index={index},format=raw"
    return console_command(work, command, headless)
