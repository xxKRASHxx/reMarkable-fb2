#!/usr/bin/env bash
# Run only in the trusted Compose packaging service.
set -euo pipefail
case ${1:-} in
	lint|build|test-artifacts) ;;
	*) echo "usage: package.sh lint|build|test-artifacts" >&2; exit 2 ;;
esac

recipe=src/packages/remarkable-fb2/VELBUILD
. "$recipe"
keys="$HOME/.config/vbuild"
mkdir -p "$TMPDIR" "$HOME/.cache/vbuild"
work=$(mktemp -d)
cache=$(mktemp -d "$HOME/.cache/vbuild/distfiles.XXXXXX")
trap 'rm -rf "$work" "$cache"' EXIT
archive=${source##*/}
bash scripts/package-source.sh "$pkgname-$pkgver" > "$cache/$archive"
if ! (cd "$cache" && sha512sum -c <<< "$sha512sums"); then
	echo "Review the source changes before updating VELBUILD. Actual archive:" >&2
	(cd "$cache" && sha512sum "$archive") >&2
	exit 1
fi

# vbuild gen insists on an anonymous HEAD of the homepage. Only the
# maintainer profile is public today. Restore the project URL before lint
# and build; abuild checks the unmodified source URL's cached distfile.
generate() {
	cp "$recipe" "$work/VELBUILD"
	printf '\nurl="https://github.com/%s"\npkgrel=%s\n' "$upstream_author" "$1" >> "$work/VELBUILD"
	vbuild -C "$work" gen
	sed -i "s|^url=.*|url='$url'|" "$work/APKBUILD"
}

/opt/vellum/scripts/validate-velbuild.sh "$recipe"
generate "$pkgrel"
/opt/vellum/scripts/apkbuild-lint.sh "$work/APKBUILD"
[[ $1 != lint ]] || exit 0

mkdir -p "$work/dist/$CARCH"
mkdir -p -m 700 "$keys"
private="$keys/$VBUILD_KEY_NAME.rsa"
if [[ ! -e $private ]]; then
	(umask 077; openssl genrsa -out "$private" 4096)
	openssl rsa -in "$private" -pubout -out "$private.pub"
fi

# vbuild 0.0.39 always pulls :main for the *daemon's* architecture, even
# with VBUILD_BUILDER_TAG set. Use its builder, mounts and abuild steps
# directly so the amd64-only image also runs on an arm64 Docker engine.
build_apk() {
	local revision=$1
	shift
	docker run --rm --platform linux/amd64 \
		-v /var/run/docker.sock:/var/run/docker.sock \
		-v "$work:/work" -v "$work/dist:/dist" \
		-v "$cache:/var/cache/distfiles" -v "$keys:/root/.abuild:ro" \
		-e CARCH -e SOURCE_DATE_EPOCH -e REPODEST=/dist \
		-e PACKAGER_PRIVKEY="/root/.abuild/$VBUILD_KEY_NAME.rsa" \
		-e VBUILD_WORKDIR="$work" -e VBUILD_DISTFILES="$cache" \
		"$VBUILD_BUILDER" abuild -C /work -d -F -r validate "$@" rootpkg
	apkfile="$work/dist/$CARCH/$pkgname-$pkgver-r$revision.apk"
	apk verify --keys-dir "$keys" "$apkfile"
	bash scripts/test-notices.sh "$apkfile" "$work/src/$pkgname-$pkgver" "$revision"
}

# The Docker socket normally requires root. Leave artifacts writable by
# the checkout owner on Linux as well as through Colima's VirtioFS mount.
owner=(-o "$(stat -c %u .)" -g "$(stat -c %g .)")
build_apk "$pkgrel" clean fetch unpack prepare build check
install -d "${owner[@]}" "dist/$CARCH"
install -m644 "${owner[@]}" "$apkfile" "dist/$CARCH/"
install -m644 "${owner[@]}" "$private.pub" "$cache/$archive" dist/
{
	echo "docker compose -f compose.yaml -f compose.package.yaml run --rm --build package $1"
	echo "vbuild $VBUILD_VERSION gen; vellum $VELLUM_REVISION"
	echo "SOURCE_DATE_EPOCH=$SOURCE_DATE_EPOCH"
	docker version --format 'Docker {{.Client.Version}} / engine {{.Server.Version}}'
	apk list --installed abuild atools apk-tools tar gzip
	echo "abuild -C /work -d -F -r validate clean fetch unpack prepare build check rootpkg"
	echo "$image"
	docker image inspect --format '{{.Id}} {{.Architecture}} {{.RepoDigests}}' \
		remarkable-fb2-package:local "$VBUILD_BUILDER" "$image"
	(cd dist && sha256sum "$CARCH/${apkfile##*/}" "$archive" "$VBUILD_KEY_NAME.rsa.pub")
} | tee "$work/package-build.txt"
install -m644 "${owner[@]}" "$work/package-build.txt" dist/

if [[ $1 == test-artifacts ]]; then
	# Same verified build, different package revision. Never stage r1 for release.
	install -d "${owner[@]}" dist/vellum-test
	install -m644 "${owner[@]}" "$apkfile" dist/vellum-test/base.apk
	install -m644 "${owner[@]}" "$private.pub" dist/vellum-test/
	generate "$((pkgrel+1))"
	build_apk "$((pkgrel+1))"
	install -m644 "${owner[@]}" "$apkfile" dist/vellum-test/upgrade.apk
fi
