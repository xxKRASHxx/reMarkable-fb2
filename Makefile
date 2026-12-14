.PHONY: build test device package env run debug

PKG ?= fb2d
FB2 ?=

build:
	scripts/dev.sh cargo build --locked --workspace

test:
	scripts/dev.sh cargo test --locked --workspace

device:
	scripts/dev.sh cargo zigbuild --release --locked --target aarch64-unknown-linux-musl --workspace

package: device
	scripts/package.sh

env:
	scripts/dev.sh rebuild

run:
	scripts/dev.sh cargo run --locked -p $(PKG) -- $(FB2)

debug: build
	scripts/dev.sh rust-lldb -- /var/tmp/remarkable-fb2/target/debug/$(PKG) $(FB2)
