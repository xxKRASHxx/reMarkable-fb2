#!/usr/bin/env bash
# Run only in the trusted Compose packaging service.
set -euo pipefail
case ${1:-} in
	source-archive)
		# release-prep needs the new archive before updating the recipe checksum.
		output=$(mktemp dist/.source.XXXXXX)
		trap 'rm -f "$output"' EXIT
		bash scripts/package-source.sh "$2" > "$output"
		chmod 644 "$output"
		chown --reference=. "$output"
		mv -fT "$output" "dist/$2.tar.gz"
		exit ;;
	lint|build|test-artifacts) ;;
	*) echo "usage: package.sh source-archive NAME|lint|build|test-artifacts" >&2; exit 2 ;;
esac

recipe=src/packages/remarkable-fb2/VELBUILD
# shellcheck source=src/packages/remarkable-fb2/VELBUILD
. "$recipe"
mkdir -p "$TMPDIR" "$HOME/.cache/vbuild"
work=$(mktemp -d)
cache=$(mktemp -d "$HOME/.cache/vbuild/distfiles.XXXXXX")
sign=$(mktemp -d)
trap 'rm -rf "$work" "$cache" "$sign"' EXIT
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

[[ $SOURCE_COMMIT =~ ^[0-9a-f]{40}$ ]] || { echo 'Missing source commit' >&2; exit 1; }
mkdir -p "$work/dist/$CARCH"
builddir="$work/src/$pkgname-$pkgver"
candidate="$pkgname-$pkgver-r$pkgrel.apk"

# abuild v2 calls abuild-sign on the compressed control member immediately
# before joining it to data.tar.gz. Defer that call until both builds have
# exited. The control member already contains abuild's SHA-256 of the data.
cat > "$work/defer-sign" <<'EOF'
#!/bin/sh
set -eu
test "$*" = '-q control.tar.gz'
cp control.tar.gz data.tar.gz /work/
EOF
chmod 755 "$work/defer-sign"

# vbuild 0.0.39 always pulls :main for the *daemon's* architecture, even
# with VBUILD_BUILDER_TAG set. Use its builder, mounts and abuild steps
# directly so the amd64-only image also runs on an arm64 Docker engine.
build_payload() {
	local name=$1
	shift
	docker run --rm --platform linux/amd64 \
		-v /var/run/docker.sock:/var/run/docker.sock \
		-v "$work:/work" -v "$work/dist:/dist" \
		-v "$cache:/var/cache/distfiles" -v "$work/defer-sign:/usr/bin/abuild-sign:ro" \
		-e CARCH -e SOURCE_DATE_EPOCH -e REPODEST=/dist \
		-e VBUILD_WORKDIR="$work" -e VBUILD_DISTFILES="$cache" \
		"$VBUILD_BUILDER" abuild -C /work -d -F -r validate "$@" rootpkg
	mv "$work/control.tar.gz" "$sign/$name.tar.gz"
	mv "$work/data.tar.gz" "$work/$name.data"
}

build_payload base clean fetch unpack prepare build check
controls=(base.tar.gz)
if [[ $1 == test-artifacts ]]; then
	generate "$((pkgrel+1))"
	build_payload upgrade
	controls+=(upgrade.tar.gz)
fi

if [[ -n ${VELLUM_RELEASE_KEY_FILE:-}${VELLUM_RELEASE_PUBLIC_KEY_SHA256:-} ]]; then
	private=${VELLUM_RELEASE_KEY_FILE:?Missing release key file}
	: "${VELLUM_RELEASE_PUBLIC_KEY_SHA256:?Missing release public key fingerprint}"
	public=vellum-release.rsa.pub
else
	keys="$HOME/.config/vbuild"
	[[ -z ${CI:-} ]] || keys="$work/disposable"
	(umask 077; mkdir -p "$keys")
	private="$keys/vellum-dev.rsa"
	public=vellum-dev.rsa.pub
	if [[ ! -e $private ]]; then
		(umask 077; openssl genrsa -out "$private" 4096)
	fi
fi
docker run --rm --platform linux/amd64 --network none \
	--mount "type=bind,source=$private,target=/run/signing-key,readonly" \
	-v "$sign:/sign" -v "$PWD/scripts/package-sign.sh:/sign.sh:ro" \
	-e SOURCE_DATE_EPOCH -e VELLUM_RELEASE_PUBLIC_KEY_SHA256 \
	remarkable-fb2-package:local bash /sign.sh "$public" "${controls[@]}"

verify_apk() {
	local name=$1 revision=$2
	cat "$sign/$name.tar.gz" "$work/$name.data" > "$work/$name.apk"
	apk verify --keys-dir "$work/public" "$work/$name.apk"
	bash scripts/test-notices.sh "$work/$name.apk" "$builddir" "$revision" "$public"
}
mkdir "$work/public"
mv "$sign/$public" "$work/public/"
verify_apk base "$pkgrel"
if [[ $1 == test-artifacts ]]; then
	verify_apk upgrade "$((pkgrel+1))"
fi

# The Docker socket normally requires root. Leave artifacts writable by
# the checkout owner on Linux as well as through Colima's VirtioFS mount.
owner=(-o "$(stat -c %u .)" -g "$(stat -c %g .)")
install -d "${owner[@]}" "dist/$CARCH"
install -m644 "${owner[@]}" "$work/base.apk" "dist/$CARCH/$candidate"
install -m644 "${owner[@]}" "$work/public/$public" "$cache/$archive" dist/
install -m755 "${owner[@]}" "$builddir/dist/"{fb2d,fb2-convert} dist/
install -m644 "${owner[@]}" "$builddir/dist/"{LICENSE,THIRD-PARTY-NOTICES.txt,COPYRIGHT-library.html} dist/
files=("$CARCH/$candidate" "$archive" "$public" fb2d fb2-convert LICENSE THIRD-PARTY-NOTICES.txt COPYRIGHT-library.html)
if [[ $1 == test-artifacts ]]; then
	install -d "${owner[@]}" dist/vellum-test
	install -m644 "${owner[@]}" "$work/"{base,upgrade}.apk "$work/public/$public" dist/vellum-test/
	files+=(vellum-test/upgrade.apk)
	cmp "dist/$CARCH/$candidate" dist/vellum-test/base.apk
	cmp "dist/$public" "dist/vellum-test/$public"
fi
(cd dist && sha256sum "${files[@]}") > "$work/hashes"
{
	echo "docker compose -f compose.yaml -f compose.package.yaml run --rm --build -T package $1"
	echo "vbuild $VBUILD_VERSION gen; vellum $VELLUM_REVISION"
	echo "SOURCE_COMMIT=$SOURCE_COMMIT"
	echo "SOURCE_DATE_EPOCH=$SOURCE_DATE_EPOCH"
	docker version --format 'Docker {{.Client.Version}} / engine {{.Server.Version}}'
	apk list --installed abuild atools apk-tools tar gzip
	echo "abuild -C /work -d -F -r validate clean fetch unpack prepare build check rootpkg"
	echo "$image"
	docker image inspect --format '{{.Id}} {{.Architecture}} {{.RepoDigests}}' \
		remarkable-fb2-package:local "$VBUILD_BUILDER" "$image"
	cat "$work/hashes"
} | tee "$work/package-build.txt"
install -m644 "${owner[@]}" "$work/package-build.txt" dist/
(cd dist && sha256sum -c "$work/hashes")
