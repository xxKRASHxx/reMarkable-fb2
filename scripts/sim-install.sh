#!/bin/sh
# Install the static aarch64 binary and device-files/ in one offline update.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
checkout=${REMARKABLE_FB2_STATE:-/var/tmp/remarkable-fb2}/eink-emulator
guest_bin=/var/tmp/remarkable-fb2/target/aarch64-unknown-linux-musl/release/fb2d

if [ ! -f "$checkout/machines/paperpro/disk.qcow2" ]; then
	printf '%s\n' "Paper Pro instance is missing. Run: scripts/simulator.sh setup ferrari" >&2
	exit 1
fi

"$root/scripts/dev.sh" cargo build --release --locked -p fb2d --target aarch64-unknown-linux-musl
mkdir -p "$root/dist"
"$root/scripts/dev.sh" cp "$guest_bin" dist/fb2d
chmod +x "$root/dist/fb2d"

cd "$checkout"
python3 "$root/scripts/device-files.py" paperpro --fb2d "$root/dist/fb2d"
printf '%s\n' "Open Debug: Paper Pro and run: /home/fb2d"
