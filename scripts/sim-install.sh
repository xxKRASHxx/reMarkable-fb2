#!/bin/sh
# Put the static aarch64 fb2d binary on the stopped Paper Pro disk.
# It shows up as /home/fb2d the next time that simulator boots.
# reMarkable 1 and 2 are 32-bit, so this file cannot run there.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
state=${REMARKABLE_FB2_STATE:-/var/tmp/remarkable-fb2}
checkout=$state/eink-emulator
disk=$checkout/machines/paperpro/disk.qcow2
qemu_img=$checkout/qemu/build/qemu-img
guest_bin=/var/tmp/remarkable-fb2/target/aarch64-unknown-linux-musl/release/fb2d
staged=$root/dist/fb2d
work=$state/sim-install

if pgrep -f 'qemu-system-.* -name paperpro ' >/dev/null 2>&1; then
	printf '%s\n' "Paper Pro is running. Close that window, then run this again." >&2
	exit 1
fi
if [ ! -f "$disk" ] || [ ! -x "$qemu_img" ]; then
	printf '%s\n' "Paper Pro instance is missing. Run: scripts/simulator.sh setup ferrari" >&2
	exit 1
fi

debugfs=""
for candidate in \
	"$(command -v debugfs 2>/dev/null || true)" \
	/opt/homebrew/opt/e2fsprogs/sbin/debugfs \
	/usr/local/opt/e2fsprogs/sbin/debugfs \
	/sbin/debugfs
do
	if [ -n "$candidate" ] && [ -x "$candidate" ]; then
		debugfs=$candidate
		break
	fi
done
if [ -z "$debugfs" ]; then
	printf '%s\n' "debugfs is missing. From the repository root, run brew bundle." >&2
	exit 1
fi

"$root/scripts/dev.sh" cargo build --release --locked -p fb2d --target aarch64-unknown-linux-musl
mkdir -p "$root/dist"
"$root/scripts/dev.sh" cp "$guest_bin" dist/fb2d
chmod +x "$staged"

rm -rf "$work"
mkdir -p "$work"
# Flatten the overlay and its base. -S keeps the empty part of the 64 GiB disk a hole.
"$qemu_img" convert -f qcow2 -O raw -S 64k "$disk" "$work/disk.raw"

python3 - "$work" "$staged" "$debugfs" <<'PY'
import errno, os, re, struct, subprocess, sys

work, binary, debugfs = sys.argv[1:]
raw_path = os.path.join(work, "disk.raw")
home_path = os.path.join(work, "home.img")
EXT_MAGIC = 1024 + 56

def sparse_copy(src, src_off, dst, dst_off, length):
    end = src_off + length
    pos = src_off
    while pos < end:
        try:
            data = os.lseek(src, pos, os.SEEK_DATA)
        except OSError as error:
            if error.errno == errno.ENXIO:
                return
            raise
        if data >= end:
            return
        hole = min(os.lseek(src, data, os.SEEK_HOLE), end)
        os.lseek(src, data, os.SEEK_SET)
        os.lseek(dst, dst_off + (data - src_off), os.SEEK_SET)
        left = hole - data
        while left:
            chunk = os.read(src, min(left, 8 * 1024 * 1024))
            if not chunk:
                raise SystemExit("short read from disk image")
            os.write(dst, chunk)
            left -= len(chunk)
        pos = hole

def partitions(path):
    size = os.path.getsize(path)
    with open(path, "rb") as disk:
        mbr = disk.read(512)
        header = disk.read(512)
        if mbr[510:512] != b"\x55\xaa" or header[:8] != b"EFI PART":
            raise SystemExit("Paper Pro disk has no GPT")
        table, count, stride = struct.unpack_from("<QII", header, 72)
        disk.seek(table * 512)
        found = []
        for _ in range(count):
            entry = disk.read(stride)
            if entry[:16] == bytes(16):
                continue
            first, last = struct.unpack_from("<QQ", entry, 32)
            name = entry[56:128].decode("utf-16le").rstrip("\x00")
            found.append((name, first * 512, (last - first + 1) * 512))
    for name, offset, length in found:
        if offset < 512 or length <= 0 or offset + length > size:
            raise SystemExit(f"partition {name} extends outside the disk")
    return found

home = None
with open(raw_path, "rb") as disk:
    for name, offset, length in partitions(raw_path):
        disk.seek(offset + EXT_MAGIC)
        if disk.read(2) == b"\x53\xef" and name == "home":
            home = (offset, length)
            break
if home is None:
    raise SystemExit("Paper Pro disk has no home filesystem")
offset, length = home

fd = os.open(home_path, os.O_RDWR | os.O_CREAT, 0o644)
os.ftruncate(fd, length)
src = os.open(raw_path, os.O_RDONLY)
try:
    sparse_copy(src, offset, fd, 0, length)
finally:
    os.close(src)
    os.close(fd)

existing = subprocess.run(
    [debugfs, "-R", "stat /fb2d", home_path],
    capture_output=True, text=True,
)
commands = os.path.join(work, "commands")
with open(commands, "w") as batch:
    if "Type: regular" in existing.stdout:
        batch.write("rm /fb2d\n")
    batch.write(
        f"write {binary} /fb2d\n"
        "set_inode_field /fb2d mode 0100755\n"
        "set_inode_field /fb2d uid 0\n"
        "set_inode_field /fb2d gid 0\n"
    )
subprocess.run([debugfs, "-w", "-f", commands, home_path], check=True)
listed = subprocess.run(
    [debugfs, "-R", "stat /fb2d", home_path],
    check=True, capture_output=True, text=True,
)
if "Type: regular" not in listed.stdout or f"Size: {os.path.getsize(binary)}" not in listed.stdout:
    raise SystemExit("fb2d was not written to the home filesystem:\n" + listed.stdout)

dumped = os.path.join(work, "fb2d.dumped")
subprocess.run([debugfs, "-R", f"dump /fb2d {dumped}", home_path], check=True)
expected = open(binary, "rb").read()
if open(dumped, "rb").read() != expected:
    raise SystemExit("home image does not contain the fb2d binary")

with open(home_path, "rb") as home_file:
    home_file.seek(1024 + 24)
    block_size = 1024 << struct.unpack("<I", home_file.read(4))[0]
extents = []
for logical, logical_end, phys, phys_end in re.findall(
    r"\((\d+)(?:-(\d+))?\):(\d+)(?:-(\d+))?", listed.stdout
):
    logical = int(logical)
    logical_end = int(logical_end or logical)
    phys = int(phys)
    phys_end = int(phys_end or phys)
    extents.append((logical, logical_end - logical + 1, phys, phys_end))
extents.sort()
if not extents:
    raise SystemExit("fb2d has no extents:\n" + listed.stdout)
# Copy the filesystem start, where the inode and allocation bitmaps live,
# through the last block the file uses.
last = max(phys_end for _, _, _, phys_end in extents)
# Extent-tree index blocks are listed as (ETBn):block.
for tree_block in re.findall(r"\(ETB\d+\):(\d+)", listed.stdout):
    last = max(last, int(tree_block))
ranges = [(0, (last + 1) * block_size)]

def write_range(src_file, dst_fd, src_pos, dst_pos, nbytes):
    src_file.seek(src_pos)
    os.lseek(dst_fd, dst_pos, os.SEEK_SET)
    left = nbytes
    while left:
        chunk = src_file.read(min(left, 8 * 1024 * 1024))
        if not chunk:
            raise SystemExit("short read while copying fb2d onto the disk")
        os.write(dst_fd, chunk)
        left -= len(chunk)

dst = os.open(raw_path, os.O_RDWR)
try:
    with open(home_path, "rb") as home_file:
        for start, nbytes in ranges:
            write_range(home_file, dst, start, offset + start, nbytes)
    # Read the extents back from the disk image and compare to the binary.
    got = bytearray(len(expected))
    for logical, count, phys, _phys_end in extents:
        os.lseek(dst, offset + phys * block_size, os.SEEK_SET)
        piece = os.read(dst, count * block_size)
        if len(piece) != count * block_size:
            raise SystemExit("short read of fb2d extents from the disk")
        start = logical * block_size
        end = min(start + len(piece), len(got))
        if start < len(got):
            got[start:end] = piece[: end - start]
finally:
    os.close(dst)
if bytes(got) != expected:
    raise SystemExit("fb2d bytes on the disk do not match the host binary")
print(f"wrote /home/fb2d ({len(expected)} bytes)")
PY

"$qemu_img" convert -f raw -O qcow2 -S 64k "$work/disk.raw" "$work/disk.qcow2"
mv "$disk" "$disk.bak"
mv "$work/disk.qcow2" "$disk"
rm -rf "$work"
printf '%s\n' "fb2d is on the Paper Pro disk at /home/fb2d."
printf '%s\n' "Open Debug: Paper Pro and run: /home/fb2d"
