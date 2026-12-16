.PHONY: build test device notices test-notices dist package env run debug

PKG ?= fb2d
FB2 ?=
DEVICE_PACKAGES ?= --workspace
RELEASE := /var/tmp/remarkable-fb2/target/aarch64-unknown-linux-musl/release

build:
	scripts/dev.sh cargo build --locked --workspace

test:
	scripts/dev.sh cargo test --locked --workspace

device:
	scripts/dev.sh env CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld \
		cargo build --release --locked --target aarch64-unknown-linux-musl $(DEVICE_PACKAGES)

notices:
	scripts/dev.sh bash scripts/notices.sh

test-notices: notices
	scripts/dev.sh bash scripts/test-notices.sh

dist: device notices
	scripts/dev.sh cp $(RELEASE)/fb2d $(RELEASE)/fb2-convert dist/

package: device notices
	scripts/package.sh

env:
	scripts/dev.sh rebuild

run:
	scripts/dev.sh cargo run --locked -p $(PKG) -- $(FB2)

debug: build
	scripts/dev.sh rust-lldb -- /var/tmp/remarkable-fb2/target/debug/$(PKG) $(FB2)
