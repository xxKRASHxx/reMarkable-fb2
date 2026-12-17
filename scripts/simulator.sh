#!/bin/sh
# Prepare an eink-emulator instance. The default target is Paper Pro.
# eink-emulator runs on the host. It is separate from the Cargo dev image.
set -eu

root=$(CDPATH='' cd -- "$(dirname "$0")/.." && pwd)
state=${REMARKABLE_FB2_STATE:-/var/tmp/remarkable-fb2}
case "$state" in
	/*) ;;
	*) state=$PWD/$state ;;
esac
export REMARKABLE_FB2_STATE="$state"
checkout=$state/eink-emulator
firmware_dir=$state/firmware

rev=a991abe423b6f01eb46abe8b36aa759d77ff5d56
repo=https://github.com/katadelos/eink-emulator.git
version=3.27.1.0

# The QEMU submodule URL is SSH. Rewrite it for this process only.
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0=url.https://github.com/.insteadOf
export GIT_CONFIG_VALUE_0=git@github.com:
export GIT_TERMINAL_PROMPT=0
export PYTHONUNBUFFERED=1

usage() {
	printf '%s\n' "Usage: scripts/simulator.sh [setup|run|list] [rm1|rm2|ferrari|chiappa]" \
		"       scripts/simulator.sh prepare|files|native-assets|install" \
		"       scripts/simulator.sh native [--reference-only | --offline EPUB] [--headless]" \
		"       scripts/simulator.sh web [--saved NAME] [--port PORT] [--headless]" \
		"       scripts/simulator.sh koreader NAME [--headless]" \
		"  NAME      paperpro, remarkable1 or remarkable2." \
		"  prepare   Build QEMU and the Paper Pro firmware base only (no saved instance)." \
		"  native-assets  Download pinned simulator extensions and jq with gh." \
		"            Paper Pro uses native import with these assets and make dist." \
		"  install   Sync built binaries and assets to the stopped, saved Paper Pro (make sim-install)." \
		"  setup     Prepare the instance and copy device-files/ into My files. Default." \
		"  run       Run setup, then open the saved instance with the USB web interface." \
		"  files     Open a temporary Paper Pro with samples and the USB web interface." \
		"            Web: localhost from port 8088; override with REMARKABLE_FB2_WEB_PORT." \
		"  list      Print saved instances." \
		"  rm1       reMarkable 1. Default target is ferrari (Paper Pro)." \
		"  rm2       reMarkable 2." \
		"  ferrari   Paper Pro." \
		"  chiappa   Paper Pro Move. Does not boot."
}

select_target() {
	id=${1:-ferrari}
	case "$id" in
	rm1)
		model=remarkable-1
		name=remarkable1
		label="reMarkable 1"
		device=rm1
		swu_sha256=c7dc3e6ff076839664c56cd271a01d3862cbd92a58e23c9852e2b3f0f76604c9
		;;
	rm2)
		model=remarkable-2
		name=remarkable2
		label="reMarkable 2"
		device=rm2
		swu_sha256=40f4b69ff4b546a9177b44e0f1b00e0e7bdc1b9694398b00b4fbca6301181ac2
		;;
	ferrari|paperpro|paper-pro)
		id=ferrari
		model=remarkable-paper-pro
		name=paperpro
		label="Paper Pro"
		device=ferrari
		swu_sha256=2a140a2200c0b770f5e152f32bd8184ca45dab1cc9bae08f0e9d2e9c782d82e3
		;;
	chiappa|move|rmppm)
		printf '%s\n' "Paper Pro Move (chiappa) does not boot in eink-emulator." >&2
		exit 1
		;;
	*)
		usage >&2
		exit 1
		;;
	esac
	swu_name=remarkable-production-image-${version}-${device}-public.swu
	swu_url=https://remarkable-software.s3.us-east-2.amazonaws.com/${swu_name}
	swu=$firmware_dir/$swu_name
}

sha256_check() {
	file=$1
	if command -v shasum >/dev/null 2>&1; then
		printf '%s  %s\n' "$swu_sha256" "$file" | shasum -a 256 -c -
	else
		printf '%s  %s\n' "$swu_sha256" "$file" | sha256sum -c -
	fi
}

export_host_path() {
	if [ -d /opt/homebrew/bin ]; then
		PATH="/opt/homebrew/bin:$PATH"
	fi
	if [ -d /usr/local/bin ]; then
		PATH="/usr/local/bin:$PATH"
	fi
	if command -v brew >/dev/null 2>&1; then
		for formula in bison flex; do
			prefix=$(brew --prefix "$formula" 2>/dev/null || true)
			if [ -n "$prefix" ] && [ -d "$prefix/bin" ]; then
				PATH="$prefix/bin:$PATH"
			fi
		done
	fi
	export PATH
}

require_host() {
	missing=""
	add_missing() {
		missing="${missing}  $1
"
	}

	if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
		add_missing "python3 >= 3.10"
	fi
	command -v git >/dev/null 2>&1 || add_missing "git"
	command -v curl >/dev/null 2>&1 || add_missing "curl"
	command -v cc >/dev/null 2>&1 || add_missing "cc (Xcode command line tools)"
	command -v ninja >/dev/null 2>&1 || add_missing "ninja"
	command -v meson >/dev/null 2>&1 || add_missing "meson"
	command -v pkg-config >/dev/null 2>&1 || add_missing "pkg-config"
	if command -v pkg-config >/dev/null 2>&1; then
		pkg-config --exists glib-2.0 || add_missing "glib"
		pkg-config --exists pixman-1 || add_missing "pixman"
		pkg-config --exists gnutls || add_missing "gnutls"
	fi

	mke2fs=""
	for candidate in \
		"$(command -v mke2fs 2>/dev/null || true)" \
		/opt/homebrew/opt/e2fsprogs/sbin/mke2fs \
		/usr/local/opt/e2fsprogs/sbin/mke2fs
	do
		if [ -n "$candidate" ] && [ -x "$candidate" ]; then
			mke2fs=$candidate
			break
		fi
	done
	if [ -z "$mke2fs" ]; then
		add_missing "e2fsprogs (mke2fs)"
	fi

	if [ -n "$missing" ]; then
		printf '%s\n' "The simulator needs host packages that are not installed:" "$missing" >&2
		if [ "$(uname -s)" = Darwin ]; then
			printf '%s\n' "From the repository root, run brew bundle." >&2
		fi
		exit 1
	fi
}

ensure_checkout() {
	if [ -e "$checkout" ] && [ ! -d "$checkout/.git" ]; then
		printf '%s\n' "Refusing to replace $checkout because it is not a git checkout." >&2
		exit 1
	fi
	if [ ! -d "$checkout/.git" ]; then
		mkdir -p "$state"
		git clone "$repo" "$checkout"
	fi
	current=$(git -C "$checkout" rev-parse HEAD)
	if [ "$current" != "$rev" ]; then
		git -C "$checkout" fetch origin
		git -C "$checkout" checkout "$rev"
	fi
	if [ ! -e "$checkout/qemu/.git" ]; then
		git -C "$checkout" submodule update --init --depth 1 qemu
	fi
}

ensure_firmware() {
	mkdir -p "$firmware_dir"
	if [ ! -f "$swu" ] || ! sha256_check "$swu" >/dev/null 2>&1; then
		tmp=$firmware_dir/$swu_name.partial
		curl -fL --retry 5 --retry-delay 2 -o "$tmp" "$swu_url"
		sha256_check "$tmp"
		mv "$tmp" "$swu"
	fi
	if [ ! -d "$checkout/firmware/$model" ]; then
		(cd "$checkout" && ./eink import "$swu" --model "$model")
	fi
}

prepare_firmware() {
	export_host_path
	require_host
	ensure_checkout
	ensure_firmware
	(cd "$checkout" && ./eink build)
}

prepare() {
	prepare_firmware
	if [ ! -f "$checkout/machines/$name/machine.json" ]; then
		(cd "$checkout" && ./eink create "$name" --model "$model")
	fi
}

setup() {
	prepare
	python3 -B -m scripts.sim sync "$name"
	printf '%s\n' "$label instance $name is ready ($version, eink-emulator $rev)."
	if [ "$id" = ferrari ]; then
		printf '%s\n' "Open it with: scripts/simulator.sh run"
	else
		printf '%s\n' "Open it with: scripts/simulator.sh run $id"
	fi
}

action=${1:-setup}
target=${2:-ferrari}
cd "$root"
case "$action" in
native|web|koreader)
	export_host_path
	exec python3 -B -m scripts.sim "$@"
	;;
install)
	[ "$#" -eq 1 ] || { usage >&2; exit 1; }
	disk=$checkout/machines/paperpro/disk.qcow2
	if [ ! -f "$disk" ] || [ -L "$disk" ]; then
		printf '%s\n' "Paper Pro instance is missing. Run: scripts/simulator.sh setup ferrari" >&2
		exit 1
	fi
	export_host_path
	exec python3 -B -m scripts.sim sync paperpro --require-native
	;;
native-assets)
	[ "$#" -eq 1 ] || { usage >&2; exit 1; }
	export_host_path
	mkdir -p target
	gh release download v19-23052026 -R asivery/rm-xovi-extensions -p xovi-aarch64.tar.gz -D target --skip-existing
	gh release download v0.4.0 -R rmitchellscott/rm-librarian -p librarian-aarch64.so -D target --skip-existing
	gh release download jq-1.8.1 -R jqlang/jq -p jq-linux-arm64 -D target --skip-existing
	exec python3 -B -m scripts.sim check-assets
	;;
setup)
	select_target "$target"
	setup
	;;
prepare)
	[ "$#" -eq 1 ] || { usage >&2; exit 1; }
	select_target ferrari
	prepare_firmware
	exec python3 -B -m scripts.sim prepare
	;;
files)
	[ "$#" -eq 1 ] || { usage >&2; exit 1; }
	select_target ferrari
	prepare_firmware
	exec python3 -B -m scripts.sim files
	;;
run)
	select_target "$target"
	setup
	exec python3 -B -m scripts.sim web --saved "$name"
	;;
list)
	export_host_path
	require_host
	ensure_checkout
	(cd "$checkout" && ./eink build)
	(cd "$checkout" && ./eink list)
	;;
-h|--help|help)
	usage
	;;
*)
	usage >&2
	exit 1
	;;
esac
