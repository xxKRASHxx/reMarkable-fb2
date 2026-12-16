#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
recipe="$root/src/packages/remarkable-fb2"
stage="$root/dist/remarkable-fb2"
release=/var/tmp/remarkable-fb2/target/aarch64-unknown-linux-musl/release

mkdir -p "$stage"
cp "$recipe/VELBUILD" "$recipe/fb2d.service" "$root/dist/LICENSE" \
	"$root/scripts/native-register.sh" "$root/scripts/native-folder.jq" \
	"$root/dist/THIRD-PARTY-NOTICES.txt" "$root/dist/COPYRIGHT-library.html" "$stage/"
# Destinations are relative to the guest workdir, which is the repo root on both runtimes.
"$root/scripts/dev.sh" cp "$release/fb2d" "$release/fb2-convert" dist/remarkable-fb2/

if ! command -v vbuild >/dev/null 2>&1; then
	printf '%s\n' "vbuild is not on PATH. Staged package is in dist/remarkable-fb2/." >&2
	printf '%s\n' "Install vbuild from https://github.com/Eeems/vbuild/releases to build the apk." >&2
	exit 1
fi

cd "$stage"
vbuild
