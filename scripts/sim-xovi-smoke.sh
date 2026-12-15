#!/bin/sh
# Create a disposable Paper Pro instance and stage a pinned XOVI smoke test.
# Leaves the existing paperpro instance alone. Artifacts live under
# /var/tmp/remarkable-fb2/xovi-smoke.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
state=${REMARKABLE_FB2_STATE:-/var/tmp/remarkable-fb2}
checkout=$state/eink-emulator
name=xovi-smoke
disk=$checkout/machines/$name/disk.qcow2
qemu_img=$checkout/qemu/build/qemu-img
work=$state/xovi-smoke/stage-work
artifacts=$state/xovi-smoke
xovi_so=$artifacts/xovi-aarch64.so
smoke_so=$artifacts/dist/fb2-xovi-smoke.so
xovi_sha256=d4df820c25c634c511de11067279d8310fa4f656dc52bd4540db6beac4ffd446

usage() {
	printf '%s\n' \
		"Usage: scripts/sim-xovi-smoke.sh [create|stage|status]" \
		"  create   Create the disposable $name instance from local firmware." \
		"  stage    Write XOVI and the smoke extension onto the stopped disk." \
		"  status   Print instance and artifact status."
}

sha256_file() {
	if command -v shasum >/dev/null 2>&1; then
		shasum -a 256 "$1" | awk '{print $1}'
	else
		sha256sum "$1" | awk '{print $1}'
	fi
}

require_debugfs() {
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
}

require_stopped() {
	if pgrep -f "qemu-system-.* -name ${name} " >/dev/null 2>&1; then
		printf '%s\n' "$name is running. Close that window, then run this again." >&2
		exit 1
	fi
}

create_instance() {
	if [ "$name" = paperpro ]; then
		printf '%s\n' "Refusing to use the paperpro instance." >&2
		exit 1
	fi
	if [ -e "$checkout/machines/$name" ]; then
		printf '%s\n' "Instance $name already exists at $checkout/machines/$name" >&2
		exit 1
	fi
	if [ ! -x "$checkout/eink" ]; then
		printf '%s\n' "eink-emulator is missing. Run: scripts/simulator.sh setup ferrari" >&2
		exit 1
	fi
	# Reuse the already-imported Paper Pro firmware. Do not pass --firmware.
	(cd "$checkout" && ./eink create "$name" --model remarkable-paper-pro)
	printf '%s\n' "Created disposable instance $name."
}

stage_disk() {
	require_stopped
	require_debugfs
	if [ ! -f "$disk" ] || [ ! -x "$qemu_img" ]; then
		printf '%s\n' "Instance $name is missing. Run: scripts/sim-xovi-smoke.sh create" >&2
		exit 1
	fi
	if [ ! -f "$xovi_so" ] || [ ! -f "$smoke_so" ]; then
		printf '%s\n' "XOVI smoke artifacts are missing under $artifacts" >&2
		exit 1
	fi
	got=$(sha256_file "$xovi_so")
	if [ "$got" != "$xovi_sha256" ]; then
		printf '%s\n' "xovi-aarch64.so hash mismatch: $got" >&2
		exit 1
	fi
	file "$xovi_so" | grep -q 'ARM aarch64' || {
		printf '%s\n' "xovi-aarch64.so is not aarch64" >&2
		exit 1
	}
	file "$smoke_so" | grep -q 'ARM aarch64' || {
		printf '%s\n' "fb2-xovi-smoke.so is not aarch64" >&2
		exit 1
	}

	rm -rf "$work"
	mkdir -p "$work"
	"$qemu_img" convert -f qcow2 -O raw -S 64k "$disk" "$work/disk.raw"

	python3 - "$work" "$xovi_so" "$smoke_so" "$debugfs" <<'PY'
import errno, os, re, struct, subprocess, sys

work, xovi_so, smoke_so, debugfs = sys.argv[1:]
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

def exists_dir(path):
    listed = subprocess.run(
        [debugfs, "-R", f"stat {path}", home_path],
        capture_output=True, text=True,
    )
    return "Type: directory" in listed.stdout

def exists_file(path):
    listed = subprocess.run(
        [debugfs, "-R", f"stat {path}", home_path],
        capture_output=True, text=True,
    )
    return "Type: regular" in listed.stdout

def ensure_dir(path):
    if exists_dir(path):
        return
    parent = os.path.dirname(path.rstrip("/"))
    if parent and parent != "/" and not exists_dir(parent):
        ensure_dir(parent)
    completed = subprocess.run(
        [debugfs, "-w", "-R", f"mkdir {path}", home_path],
        capture_output=True, text=True,
    )
    if completed.returncode != 0 or not exists_dir(path):
        raise SystemExit(
            f"failed to create directory {path}:\n"
            f"{completed.stdout}{completed.stderr}"
        )

def write_file(host_path, guest_path, mode="0100755"):
    parent = os.path.dirname(guest_path)
    ensure_dir(parent)
    commands = os.path.join(work, "commands")
    with open(commands, "w") as batch:
        if exists_file(guest_path):
            batch.write(f"rm {guest_path}\n")
        batch.write(
            f"write {host_path} {guest_path}\n"
            f"set_inode_field {guest_path} mode {mode}\n"
            f"set_inode_field {guest_path} uid 0\n"
            f"set_inode_field {guest_path} gid 0\n"
        )
    subprocess.run([debugfs, "-w", "-f", commands, home_path], check=True)
    listed = subprocess.run(
        [debugfs, "-R", f"stat {guest_path}", home_path],
        check=True, capture_output=True, text=True,
    )
    size = os.path.getsize(host_path)
    if "Type: regular" not in listed.stdout or f"Size: {size}" not in listed.stdout:
        raise SystemExit(f"{guest_path} was not written:\n{listed.stdout}")
    dumped = os.path.join(work, os.path.basename(guest_path) + ".dumped")
    subprocess.run([debugfs, "-R", f"dump {guest_path} {dumped}", home_path], check=True)
    if open(dumped, "rb").read() != open(host_path, "rb").read():
        raise SystemExit(f"{guest_path} contents do not match the host file")
    return listed.stdout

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

# Guest /home/root/... lives at /root/... on the home filesystem.
ensure_dir("/root")
ensure_dir("/root/xovi")
ensure_dir("/root/xovi/extensions.d")
ensure_dir("/root/xovi/exthome")
ensure_dir("/root/xovi/exthome/fb2-xovi-smoke")
ensure_dir("/root/xovi/inactive-extensions")
xovi_stat = write_file(xovi_so, "/root/xovi/xovi.so")
smoke_stat = write_file(smoke_so, "/root/xovi/extensions.d/fb2-xovi-smoke.so")

with open(home_path, "rb") as home_file:
    home_file.seek(1024 + 24)
    block_size = 1024 << struct.unpack("<I", home_file.read(4))[0]

def last_block(stat_text):
    last = 0
    for logical, logical_end, phys, phys_end in re.findall(
        r"\((\d+)(?:-(\d+))?\):(\d+)(?:-(\d+))?", stat_text
    ):
        phys_end = int(phys_end or phys)
        last = max(last, phys_end)
    for tree_block in re.findall(r"\(ETB\d+\):(\d+)", stat_text):
        last = max(last, int(tree_block))
    return last

# Also cover newly created directory inodes and bitmaps near the start.
last = max(last_block(xovi_stat), last_block(smoke_stat), 256)
ranges = [(0, (last + 1) * block_size)]

def write_range(src_file, dst_fd, src_pos, dst_pos, nbytes):
    src_file.seek(src_pos)
    os.lseek(dst_fd, dst_pos, os.SEEK_SET)
    left = nbytes
    while left:
        chunk = src_file.read(min(left, 8 * 1024 * 1024))
        if not chunk:
            raise SystemExit("short read while copying staged files onto the disk")
        os.write(dst_fd, chunk)
        left -= len(chunk)

dst = os.open(raw_path, os.O_RDWR)
try:
    with open(home_path, "rb") as home_file:
        for start, nbytes in ranges:
            write_range(home_file, dst, start, offset + start, nbytes)
finally:
    os.close(dst)

print("staged /home/root/xovi/xovi.so")
print("staged /home/root/xovi/extensions.d/fb2-xovi-smoke.so")
print("staged /home/root/xovi/exthome/fb2-xovi-smoke/")
PY

	"$qemu_img" convert -f raw -O qcow2 -S 64k "$work/disk.raw" "$work/disk.qcow2"
	mv "$disk" "$disk.bak"
	mv "$work/disk.qcow2" "$disk"
	rm -rf "$work"
	printf '%s\n' "XOVI smoke files are on $name."
	printf '%s\n' "Boot with: (cd $checkout && ./eink run $name --serial-socket --qmp-socket -- -display cocoa,show-cursor=on,zoom-to-fit=on)"
}

status() {
	printf 'instance: %s\n' "$name"
	if [ -f "$disk" ]; then
		ls -l "$disk"
	else
		printf '%s\n' "disk missing"
	fi
	printf 'artifacts:\n'
	ls -l "$xovi_so" "$smoke_so" 2>/dev/null || true
	if [ -f "$xovi_so" ]; then
		printf 'xovi sha256: %s\n' "$(sha256_file "$xovi_so")"
	fi
	if [ -f "$smoke_so" ]; then
		printf 'smoke sha256: %s\n' "$(sha256_file "$smoke_so")"
	fi
}

action=${1:-status}
case "$action" in
create)
	create_instance
	;;
stage)
	stage_disk
	;;
status)
	status
	;;
-h|--help|help)
	usage
	;;
*)
	usage >&2
	exit 1
	;;
esac
