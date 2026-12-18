#!/usr/bin/env bash
# Verify the tested candidate, or hash the flat release files named by Make.
set -euo pipefail
export LC_ALL=C
mode=$1
shift
if [[ $mode == candidate ]]; then
	# Local simulator reruns use the same record verification as Actions.
	exec python3 -B - <<'PY'
from scripts.release import DIST, RECORD, Package, version

try:
    record = (DIST / RECORD).read_text().splitlines()
    signed = any(line.endswith("  vellum-release.rsa.pub") for line in record)
    package = Package(version.RECIPE.read_text(), version.git("rev-parse", "HEAD").strip(), signed)
    for name in package.candidate:
        path = DIST / name
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"invalid candidate file: {name}")
    package.verify_record(DIST)
except (OSError, ValueError) as error:
    raise SystemExit(f"{error}. Restore the tested candidate or run make package-artifacts.")
PY
fi

[[ $# == 5 ]] || { echo 'Stage exactly one Vellum public key' >&2; exit 1; }
[[ ! -L dist/release ]] || exit 1
cd dist/release
shopt -s dotglob
for file in *; do
	[[ -f $file && ! -L $file && -s $file ]] || { echo "Invalid asset: $file" >&2; exit 1; }
	case $file in
		SHA256SUMS|"$1"|"$2"|"$3"|"$4"|"$5") ;;
		*) echo "Unexpected asset: $file" >&2; exit 1 ;;
	esac
done

tmp=$(mktemp .checksums.XXXXXX)
trap 'rm -f "$tmp"' EXIT
if command -v sha256sum >/dev/null; then
	sha256sum "$@" > "$tmp"
else
	shasum -a 256 "$@" > "$tmp"
fi
case $mode in
	write) chmod 644 "$tmp"; mv "$tmp" SHA256SUMS ;;
	check) cmp "$tmp" SHA256SUMS ;;
	*) exit 2 ;;
esac
