#!/bin/bash
# Keep the editor's cargo shim on the same Docker environment as Make.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
if [ "${1:-}" = "rebuild" ]; then
	shift
	make --no-print-directory -C "$root" env >&2
	[ "$#" -gt 0 ] || exit 0
fi
[ "$#" -gt 0 ] || set -- bash
printf -v DEV_COMMAND ' %q' "$@"
export DEV_COMMAND
exec make --no-print-directory -s -C "$root" dev-exec
