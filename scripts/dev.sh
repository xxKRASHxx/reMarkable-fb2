#!/bin/sh
# Run a command in the dev environment.
# macOS uses Apple container. Every other OS uses Docker Compose.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
name=remarkable-fb2
image=remarkable-fb2-dev:local

rebuild=0
if [ "${1:-}" = "rebuild" ]; then
	rebuild=1
	shift
fi

tty_flags() {
	if [ -t 0 ] && [ -t 1 ]; then
		printf '%s' "-it"
	else
		printf '%s' "-T"
	fi
}

# container machine create/run only share $HOME (--home-mount ro|rw|none).
# There is no flag to mount another host directory into the machine.
require_home_checkout() {
	home=${HOME:-}
	home=${home%/}
	case "$home" in
	/*)
		case "$root" in
		"$home"|"$home"/*)
			return
			;;
		esac
		;;
	esac
	printf '%s\n' "The checkout must live under the home directory because Apple container only shares that directory." >&2
	exit 1
}

ensure_darwin() {
	if ! command -v container >/dev/null 2>&1; then
		printf '%s\n' "Apple container is not on PATH." >&2
		printf '%s\n' "From the repository root, run brew bundle, then container system kernel set --recommended." >&2
		exit 1
	fi
	require_home_checkout
	container system start --disable-kernel-install
	if [ "$rebuild" -eq 1 ]; then
		container machine stop "$name" >/dev/null 2>&1 || true
		container machine delete "$name" >/dev/null 2>&1 || true
	fi
	if [ "$rebuild" -eq 1 ] || ! container machine list -q | grep -qx "$name"; then
		container build -t "$image" "$root"
		container machine create "$image" --name "$name" --set-default
	fi
}

ensure_docker() {
	if ! command -v docker >/dev/null 2>&1; then
		printf '%s\n' "Docker is not on PATH." >&2
		exit 1
	fi
	if [ "$rebuild" -eq 1 ]; then
		docker compose -f "$root/compose.yaml" up -d --build --force-recreate
	else
		docker compose -f "$root/compose.yaml" up -d
	fi
}

interactive=""
if [ -t 0 ] && [ -t 1 ]; then
	interactive="-i -t"
fi

if [ "$(uname -s)" = "Darwin" ]; then
	ensure_darwin
	if [ $# -eq 0 ]; then
		if [ "$rebuild" -eq 1 ]; then
			exit 0
		fi
		# shellcheck disable=SC2086
		exec container machine run -n "$name" \
			-e CARGO_HOME=/opt/cargo \
			-e RUSTUP_HOME=/opt/rustup \
			-e CARGO_TARGET_DIR=/var/tmp/remarkable-fb2/target \
			-e ZIG_GLOBAL_CACHE_DIR=/opt/zig-cache \
			-e PATH=/opt/cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
			-w "$root" \
			$interactive
	fi
	# shellcheck disable=SC2086
	exec container machine run -n "$name" \
		-e CARGO_HOME=/opt/cargo \
		-e RUSTUP_HOME=/opt/rustup \
		-e CARGO_TARGET_DIR=/var/tmp/remarkable-fb2/target \
		-e ZIG_GLOBAL_CACHE_DIR=/opt/zig-cache \
		-e PATH=/opt/cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
		-w "$root" \
		$interactive \
		-- "$@"
else
	ensure_docker
	if [ $# -eq 0 ]; then
		if [ "$rebuild" -eq 1 ]; then
			exit 0
		fi
		set -- bash
	fi
	flags=$(tty_flags)
	# shellcheck disable=SC2086
	exec docker compose -f "$root/compose.yaml" exec $flags -w /workspace dev "$@"
fi
