#!/usr/bin/env bash
# Run at the workspace root with GNU tar. Never include a directory recursively.
set -euo pipefail
export LC_ALL=C
files=(
	Cargo.toml Cargo.lock rust-toolchain.toml LICENSE
	src/fb2-convert/{Cargo.toml,main.rs}
	src/fb2d/{Cargo.toml,archive.rs,drive.rs,epub.rs,inbox.rs,main.rs,native.rs,queue.rs,storage.rs,worker.rs}
	src/packages/remarkable-fb2/fb2d.service
	scripts/{native-register.sh,native-folder.jq,notices.sh}
	third-party/{musl-COPYRIGHT,compiler-rt-CREDITS,compiler-rt-LICENSE,libunwind-LICENSE}
)
if [[ $1 == --list ]]; then
	printf '%s\n' "${files[@]}"
	exit
fi
[[ $1 =~ ^remarkable-fb2-[0-9][0-9a-z._]*$ ]] || { echo "Invalid package version" >&2; exit 1; }
# Snapshot in the container: simultaneous reads through different VirtioFS
# mounts can otherwise trigger GNU tar's "file changed as we read it".
stage=$(mktemp -d /tmp/fb2-source.XXXXXX)
trap 'rm -rf "$stage"' EXIT
cp --no-dereference --parents "${files[@]}" "$stage/"
cd "$stage"
for file in "${files[@]}"; do
	[[ -f $file && ! -L $file ]] || { echo "Expected regular file: $file" >&2; exit 1; }
done
tar --format=ustar --owner=0 --group=0 --numeric-owner --mtime=@0 --mode=0644 \
	--no-recursion --transform="s,^,$1/," -cf - "${files[@]}" | gzip -n
