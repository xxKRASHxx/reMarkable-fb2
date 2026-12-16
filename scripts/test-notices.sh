#!/usr/bin/env bash
# Run in the development image after make notices. Never run installation hooks.
set -euo pipefail
export LC_ALL=C
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

report=dist/THIRD-PARTY-NOTICES.txt
cargo tree --locked --workspace --target aarch64-unknown-linux-musl \
	--edges normal,build --prefix none |
	awk 'NF && $1 != "fb2d" && $1 != "fb2-convert" {print $1, substr($2, 2)}' |
	sort -u > "$tmp/expected"
awk '/^=== [[:alnum:]_-]+ [0-9]+\./ && $2 != "musl" {print $2, $3}' "$report" |
	sort > "$tmp/actual"
diff -u "$tmp/expected" "$tmp/actual"
grep -Fq 'Copyright © WHATWG' "$report"
grep -Fq 'UNICODE LICENSE V3' "$report"
grep -Fq 'Mozilla Public License Version 2.0' "$report"
grep -Fq 'https://static.crates.io/crates/epub-builder/epub-builder-0.8.2.crate' "$report"
grep -Fq 'Copyright © 2005-2020 Rich Felker' "$report"
grep -Fxq 'Copyright (c) 2012-2020, Arm Limited.' "$report"
grep -Fxq 'Copyright © 1999-2019, Arm Limited.' "$report"
grep -Fq 'LLVM Exceptions to the Apache 2.0 License' "$report"
grep -Fq 'Copyright notices for The Rust Standard Library' dist/COPYRIGHT-library.html

recipe=src/packages/remarkable-fb2
. "$recipe/VELBUILD"
cmp LICENSE dist/LICENSE
grep -Fxq 'MIT License' LICENSE
grep -Fxq 'Copyright (c) 2026 Daniel Lisovoy' LICENSE
[[ $license == MIT ]]
for crate in fb2d fb2-convert; do
	[[ $(cargo tree --locked -p "$crate" --edges normal --depth 0 --format '{l}') == "$license" ]]
done

srcdir="$tmp/src"
pkgdir="$tmp/pkg"
mkdir "$srcdir"
touch "$srcdir"/{fb2d,fb2-convert,sample.fb2,sim-register.sh}
cp scripts/native-register.sh scripts/native-folder.jq "$srcdir/"
cp dist/LICENSE "$report" dist/COPYRIGHT-library.html "$recipe/fb2d.service" "$srcdir/"
mapfile -t inputs < <(awk 'NF {print $1}' <<< "$source")
mapfile -t sums < <(awk 'NF {print $1}' <<< "$sha512sums")
[[ ${#inputs[@]} == "${#sums[@]}" ]]
printf '%s\n' "${inputs[@]}" | sort > "$tmp/inputs"
package

cd "$pkgdir"
printf '%s\n' home/root/.vellum/bin/{fb2d,fb2-convert} \
	home/root/.vellum/share/remarkable-fb2/{native-register.sh,native-folder.jq} \
	home/root/.vellum/share/remarkable-fb2/{fb2d.service,LICENSE,THIRD-PARTY-NOTICES.txt,COPYRIGHT-library.html} |
	sort > "$tmp/payload"
share=home/root/.vellum/share/remarkable-fb2
test -x "$share/native-register.sh"
grep -Fq -- "--registrar /$share/native-register.sh" "$share/fb2d.service"
grep -Fq -- '--wait-for-registrar' "$share/fb2d.service"
find . ! -type d -printf '%P\n' | sort > "$tmp/installed"
diff -u "$tmp/payload" "$tmp/installed"
awk -F/ '{print $NF}' "$tmp/payload" | sort | diff -u "$tmp/inputs" -
while read -r file; do
	cmp "$srcdir/${file##*/}" "$file"
done < "$tmp/payload"
