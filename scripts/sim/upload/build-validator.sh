#!/bin/bash
# Compile the existing EPUB checks as an example in a scratch workspace.
# The package manifests, lockfile and release binaries stay unchanged.
set -euo pipefail
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cp Cargo.toml Cargo.lock "$scratch/"
mkdir "$scratch/src"
cp -R src/fb2d src/fb2-convert "$scratch/src/"
mkdir -p "$scratch/src/fb2d/examples"
cp scripts/sim/upload/check-epub.rs "$scratch/src/fb2d/examples/"
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld
cargo build --manifest-path "$scratch/Cargo.toml" --release --locked \
    --target aarch64-unknown-linux-musl -p fb2d --example check-epub
cp "$2/fb2-convert" "$2/examples/check-epub" "$1/"
