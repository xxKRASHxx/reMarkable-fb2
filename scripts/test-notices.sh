#!/usr/bin/env bash
# Test the recipe in the development image or inspect a signature-verified APK.
set -euo pipefail
export LC_ALL=C
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

recipe=src/packages/remarkable-fb2
# shellcheck source=src/packages/remarkable-fb2/VELBUILD
. "$recipe/VELBUILD"
[[ $license == MIT ]]
pkgdir="$tmp/pkg"
share=home/root/.vellum/share/remarkable-fb2
bin=home/root/.vellum/bin
mkdir "$pkgdir"
printf '%s\n' "$bin"/{fb2d,fb2-convert} "$share"/{native-register.sh,native-folder.jq} \
	"$share"/{fb2d.service,LICENSE,THIRD-PARTY-NOTICES.txt,COPYRIGHT-library.html} > "$tmp/payload"

if [[ $# == 0 ]]; then
	cargo tree --locked --workspace --target aarch64-unknown-linux-musl \
		--edges normal,build --prefix none |
		awk 'NF && $1 != "fb2d" && $1 != "fb2-convert" {print $1, substr($2, 2)}' |
		sort -u > "$tmp/expected"
	awk '/^=== [[:alnum:]_-]+ [0-9]+\./ && $2 != "musl" {print $2, $3}' dist/THIRD-PARTY-NOTICES.txt |
		sort > "$tmp/actual"
	diff -u "$tmp/expected" "$tmp/actual"
	for crate in fb2d fb2-convert; do
		[[ $(cargo tree --locked -p "$crate" --edges normal --depth 0 --format '{l}') == "$license" ]]
	done
	bash scripts/package-source.sh "$pkgname-$pkgver" | tar -xzf - -C "$tmp"
	builddir="$tmp/$pkgname-$pkgver"
	mkdir "$builddir/dist"
	touch "$builddir/dist"/{fb2d,fb2-convert,sample.fb2,sim-register.sh}
	cp dist/{LICENSE,THIRD-PARTY-NOTICES.txt,COPYRIGHT-library.html} "$builddir/dist/"
	package
else
	builddir=$2
	tar --ignore-zeros -xzf "$1" -C "$pkgdir"
	for field in "pkgname = $pkgname" "pkgver = $pkgver-r$3" "license = $license" \
		"arch = $arch" "url = $url"; do
		grep -Fxq "$field" "$pkgdir/.PKGINFO"
	done
	for dep in $depends; do
		grep -Fxq "depend = $dep" "$pkgdir/.PKGINFO"
	done
	licenses=home/root/.vellum/licenses/$pkgname
	hook=home/root/.vellum/hooks/post-os-upgrade/$pkgname
	printf '%s\n' ".SIGN.RSA.$4" .PKGINFO .post-install .post-upgrade .pre-deinstall \
		"$licenses"/{LICENSE,SOURCES} "$hook" >> "$tmp/payload"
	cmp LICENSE "$pkgdir/$licenses/LICENSE"
	grep -Fxq "$source" "$pkgdir/$licenses/SOURCES"
	test -x "$pkgdir/$hook"
	for program in "$pkgdir/$bin"/{fb2d,fb2-convert}; do
		readelf -h "$program" | grep 'Machine:.*AArch64' >/dev/null
		headers=$(readelf -l "$program")
		[[ $headers != *INTERP* ]]
	done
fi

cmp LICENSE "$pkgdir/$share/LICENSE"
cmp "$recipe/fb2d.service" "$pkgdir/$share/fb2d.service"
for file in native-register.sh native-folder.jq; do
	cmp "scripts/$file" "$pkgdir/$share/$file"
done
cd "$pkgdir"
find . ! -type d -printf '%P\n' | sort > "$tmp/installed"
sort "$tmp/payload" | diff -u - "$tmp/installed"
test -x "$bin/fb2d"
test -x "$bin/fb2-convert"
test -x "$share/native-register.sh"
grep -Fq -- "--registrar /$share/native-register.sh" "$share/fb2d.service"
grep -Fq -- '--wait-for-registrar' "$share/fb2d.service"
for file in "$bin"/{fb2d,fb2-convert} "$share"/{LICENSE,THIRD-PARTY-NOTICES.txt,COPYRIGHT-library.html}; do
	cmp "$builddir/dist/${file##*/}" "$file"
done

report="$share/THIRD-PARTY-NOTICES.txt"
grep -Fq 'Copyright © WHATWG' "$report"
grep -Fq 'UNICODE LICENSE V3' "$report"
grep -Fq 'Mozilla Public License Version 2.0' "$report"
grep -Fq 'https://static.crates.io/crates/epub-builder/epub-builder-0.8.2.crate' "$report"
grep -Fq 'Copyright © 2005-2020 Rich Felker' "$report"
grep -Fxq 'Copyright (c) 2012-2020, Arm Limited.' "$report"
grep -Fxq 'Copyright © 1999-2019, Arm Limited.' "$report"
grep -Fq 'LLVM Exceptions to the Apache 2.0 License' "$report"
grep -Fq 'Copyright notices for The Rust Standard Library' "$share/COPYRIGHT-library.html"
grep -Fxq 'MIT License' "$share/LICENSE"
grep -Fxq 'Copyright (c) 2026 Daniel Lisovoy' "$share/LICENSE"
