#!/usr/bin/env bash
# Run from the repository root in the development image (make notices).
set -euo pipefail
export LC_ALL=C
shopt -s nullglob

target=aarch64-unknown-linux-musl
rust_revision=20ddd01716a87c0fcf06ae4752d85a4abc15bcdf
llvm_revision=0a5579eb649d3634a9c30ac873300cc2944fa070
rust_docs=$(rustc --print sysroot)/share/doc/rust

die() { echo "$*" >&2; exit 1; }
rustc -vV | grep -Fx "commit-hash: $rust_revision" >/dev/null ||
	die "Rust changed. Review musl and LLVM notices per docs/redistribution.md."

mkdir -p dist
tmp=$(mktemp -d dist/.notices.XXXXXX)
trap 'rm -rf "$tmp"' EXIT

# Include build scripts and procedural macros conservatively, but not tests
# or crates specific to other targets. Only crates.io sources are supported.
cargo tree --locked --workspace --target "$target" --edges normal,build \
	--prefix none --no-dedupe --format '{p}:{l}' | sort -u > "$tmp/tree"

append() {
	[[ -s $1 ]] || die "Missing or empty notice: $1"
	printf '\n--- %s ---\n\n' "${1##*/}"
	cat "$1"
	printf '\n'
}

{
	printf 'Third-party notices for fb2d and fb2-convert (%s)\n' "$target"
	printf 'Project source: https://github.com/xxKRASHxx/reMarkable-fb2\n'
	printf 'Cargo.lock SHA-256: %s\n' "$(sha256sum Cargo.lock | cut -d' ' -f1)"
	printf 'Includes build-time dependencies. These terms cover their respective components only.\n'

	crate_pattern='^([[:alnum:]_-]+) v([[:alnum:].+-]+)( \(proc-macro\))?$'
	while IFS=: read -r package license; do
		case "$package" in
			""|"fb2d v"*|"fb2-convert v"*) continue ;;
		esac
		[[ $package =~ $crate_pattern ]] || die "Review dependency source: $package"
		name=${BASH_REMATCH[1]}
		version=${BASH_REMATCH[2]}
		[[ -n $license ]] || die "Missing license expression for $package"
		roots=("$CARGO_HOME"/registry/src/index.crates.io-*/"$name-$version")
		[[ ${#roots[@]} == 1 ]] || die "Expected one crates.io source for $package"
		dir=${roots[0]}
		licenses=("$dir"/LICENSE* "$dir"/COPYING*)
		[[ ${#licenses[@]} -gt 0 ]] || die "Missing license text for $package"

		printf '\n=== %s %s (%s) ===\n' "$name" "$version" "$license"
		if [[ $license == *MPL-2.0* ]]; then
			printf 'The unmodified source code for this component is available under MPL-2.0 at:\n'
		fi
		printf 'https://static.crates.io/crates/%s/%s-%s.crate\n' "$name" "$name" "$version"
		for file in "${licenses[@]}" "$dir"/COPYRIGHT* "$dir"/NOTICE* "$dir"/UNLICENSE*; do
			append "$file"
		done
	done < "$tmp/tree"

	printf '\n=== Rust standard library (see also COPYRIGHT-library.html) ===\n'
	printf 'https://github.com/rust-lang/rust/tree/%s/library\n' "$rust_revision"
	for license in MIT Apache-2.0 BSD-2-Clause Unicode-3.0 LLVM-exception; do
		append "$rust_docs/licenses/$license.txt"
	done
	printf '\n=== musl 1.2.5 (as patched by Rust) ===\n'
	printf 'https://github.com/rust-lang/rust/tree/%s/src/ci/docker/scripts\n' "$rust_revision"
	# The assembly headers carry a different year range than musl's summary.
	printf 'src/string/aarch64/memcpy.S and memset.S (MIT, text below):\n'
	printf 'Copyright (c) 2012-2020, Arm Limited.\n'
	append third-party/musl-COPYRIGHT
	printf '\n=== LLVM compiler-rt and libunwind ===\n'
	printf 'https://github.com/rust-lang/llvm-project/tree/%s\n' "$llvm_revision"
	append third-party/compiler-rt-LICENSE
	append third-party/compiler-rt-CREDITS
	append third-party/libunwind-LICENSE
} > "$tmp/THIRD-PARTY-NOTICES.txt"

cp LICENSE "$rust_docs/COPYRIGHT-library.html" "$tmp/"
mv "$tmp/LICENSE" "$tmp/THIRD-PARTY-NOTICES.txt" "$tmp/COPYRIGHT-library.html" dist/
