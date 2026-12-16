#!/bin/sh
# Install both ARM64 binaries and the simulator registrar in one offline update.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
checkout=${REMARKABLE_FB2_STATE:-/var/tmp/remarkable-fb2}/eink-emulator

if [ ! -f "$checkout/machines/paperpro/disk.qcow2" ]; then
	printf '%s\n' "Paper Pro instance is missing. Run: scripts/simulator.sh setup ferrari" >&2
	exit 1
fi

make -C "$root" dist
"$root/scripts/simulator.sh" native-assets

cd "$checkout"
python3 "$root/scripts/device-files.py" paperpro --require-native
printf '%s\n' "Open Debug: Paper Pro to start native FB2 import."
