#!/usr/bin/env bash
# Check host inputs before building. Only the offline signing container reads the key.
set -euo pipefail

fail() { echo "$*" >&2; exit 1; }

if [[ $1 == check ]]; then
	[[ $SOURCE_COMMIT == "$(git rev-parse HEAD)" ]] || fail "SOURCE_COMMIT must match HEAD"
	if [[ ${GITHUB_EVENT_NAME:-} == push && ${GITHUB_REF:-} == refs/heads/main ]]; then
		: "${VELLUM_RELEASE_KEY_FILE:?A main push requires the release signing key}"
	elif [[ -n ${GITHUB_ACTIONS:-} && -n ${VELLUM_RELEASE_KEY_FILE+x} ]]; then
		fail "Only a trusted main push can use the release signing key"
	fi
	if [[ -n ${VELLUM_RELEASE_KEY_FILE+x}${VELLUM_RELEASE_PUBLIC_KEY_SHA256+x} ]]; then
		key=${VELLUM_RELEASE_KEY_FILE:?Missing release key file}
		[[ ${VELLUM_RELEASE_PUBLIC_KEY_SHA256:-} =~ ^[0-9a-f]{64}$ ]] ||
			fail "Expected VELLUM_RELEASE_PUBLIC_KEY_SHA256 (SHA-256 of the PEM public key)"
		[[ -s $key && -f $key && $key == "$(realpath "$key")" && $key != "$(pwd -P)"/* ]] ||
			fail "Expected an absolute, regular release key file outside the checkout"
	fi
	exit
fi

# abuild-sign prepends the APK v2 signature to the exact compressed control
# member. This container has no checkout, Docker socket, data payload or network.
cd /sign
public=$1
shift
openssl rsa -in /run/signing-key -passin pass: -pubout -out "$public"
case $public in
	vellum-release.rsa.pub)
		printf '%s  %s\n' "${VELLUM_RELEASE_PUBLIC_KEY_SHA256:?}" "$public" | sha256sum -c - ;;
	vellum-dev.rsa.pub) ;;
	*) fail "Unknown signing identity" ;;
esac
for control in "$@"; do
	abuild-sign -k /run/signing-key -p "$public" "$control"
done
