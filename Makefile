.DEFAULT_GOAL := build
SHELL := /bin/bash
.PHONY: help build test fmt-check clippy test-host test-node device notices test-notices dist \
	package package-lint package-artifacts package-test package-test-existing web-test-existing \
	stock-upload-test stock-destination-test stock-serialized-test \
	sim-install native-assets build-qtwebapp qtwebapp-test qtwebapp-browser-test verify-candidate \
	release-prep version-check source-archive release-checksums \
	runtime docker-info dev dev-exec env stop run debug force

PKG ?= fb2d
FB2 ?=
DEVICE_PACKAGES ?= --workspace
RELEASE := /var/tmp/remarkable-fb2/target/aarch64-unknown-linux-musl/release
export PROJECT_ROOT := $(CURDIR)
export HOST_UID := $(shell id -u)
export HOST_GID := $(shell id -g)
# Use the shell's exported PATH even when macOS Make 3.81 would bypass it
# for a simple command (e.g. an editor launched without Homebrew on PATH).
COMPOSE := exec docker compose -f compose.yaml
DEV := $(COMPOSE) exec dev
PACKAGE_RUN := $(COMPOSE) -f compose.package.yaml run --rm --build -T
PACKAGE := $(PACKAGE_RUN) package
SIGN_PACKAGE := $(PACKAGE_RUN) -e VELLUM_RELEASE_KEY_FILE -e VELLUM_RELEASE_PUBLIC_KEY_SHA256 package

help: ## List commands (make defaults to build)
	@awk '/^## / { print "\n" substr($$0,4) } /^[a-z-]+:.* ## / { \
		split($$0, a, ":"); sub(/^.* ## /,""); printf "  %-24s %s\n", a[1], $$0 }' Makefile

## Docker environment

ifeq ($(shell uname -s),Darwin)
export PATH := /opt/homebrew/bin:$(PATH)
PROFILE := remarkable-fb2
PACKAGE_HOME := $(HOME)/.local/share/remarkable-fb2/package
export COLIMA_HOME := $(HOME)/.colima
PROFILE_DIR := $(COLIMA_HOME)/$(PROFILE)
export DOCKER_HOST := unix://$(PROFILE_DIR)/docker.sock
export DOCKER_CONFIG := $(PROFILE_DIR)/docker-cli
unexport DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH DOCKER_DEFAULT_PLATFORM BUILDX_BUILDER

$(PROFILE_DIR)/colima.yaml:
	@mkdir -p "$(PROFILE_DIR)"
	@cp config/colima.yaml "$@"

$(DOCKER_CONFIG)/config.json:
	@mkdir -p "$(DOCKER_CONFIG)"
	@printf '{"cliPluginsExtraDirs":["%s/lib/docker/cli-plugins"]}\n' "$$(brew --prefix)" > "$@"

runtime: $(PROFILE_DIR)/colima.yaml $(DOCKER_CONFIG)/config.json
	@docker info >/dev/null 2>&1 || { \
		mkdir -p -m 700 "$(PACKAGE_HOME)" && \
		colima start $(PROFILE) --activate=false --ssh-config=false \
			--mount "$(PROJECT_ROOT):w" --mount "$(PACKAGE_HOME):w" >&2 && \
		docker info >/dev/null; \
	}

STOP := exec colima stop $(PROFILE)
else
runtime:
	@docker info >/dev/null

STOP := $(COMPOSE) stop dev
endif

stop: ## Stop the project VM (macOS) or dev container (Linux)
	$(STOP)

docker-info: runtime ## Check Compose, Buildx and the engine
	exec docker compose version
	exec docker buildx version
	exec docker info

dev: runtime ## Start the development container
	@$(COMPOSE) up -d dev >&2

env: runtime ## Rebuild and start the development container
	$(COMPOSE) up -d --build dev

# scripts/dev.sh supplies shell-quoted arguments. Keep literal dollars intact.
dev-exec: dev
	@$(DEV) $(value DEV_COMMAND)

## Rust development
build: | dev ## Build both binaries in debug mode
	$(DEV) cargo build --locked --workspace

run: | dev ## Run PKG (default fb2d) with arguments from FB2
	$(DEV) cargo run --locked -p $(PKG) -- $(FB2)

debug: build ## Open PKG under LLDB
	$(DEV) rust-lldb -o 'settings set target.disable-aslr false' -- \
		/var/tmp/remarkable-fb2/target/debug/$(PKG) $(FB2)

## Checks
test: | dev ## Run locked Rust workspace tests
	$(DEV) cargo test --locked --workspace

fmt-check: | dev ## Check formatting in the pinned Rust image
	$(DEV) cargo fmt --all -- --check

clippy: | dev ## Lint all Rust targets
	$(DEV) cargo clippy --workspace --locked --all-targets -- -D warnings

test-host: ## Run Python adapter tests without QEMU
	python3 -B -m unittest discover -s tests -p 'test_*.py'

test-node: ## Test the web import callback
	node tests/test_web_import.js

test-notices: notices ## Verify licenses and installed file list
	$(DEV) bash scripts/test-notices.sh

package-lint: | runtime ## Validate VELBUILD, source checksum and generated APKBUILD
	$(PACKAGE) lint

## Device and simulator
device: | dev ## Cross-compile static ARM64 binaries
	$(DEV) env CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld \
		cargo build --release --locked --target aarch64-unknown-linux-musl $(DEVICE_PACKAGES)

notices: | dev ## Generate license notices in dist/
	$(DEV) bash scripts/notices.sh

dist: device notices ## Stage ARM64 binaries and notices for local use
	$(DEV) cp $(RELEASE)/fb2d $(RELEASE)/fb2-convert dist/

native-assets: ## Fetch and verify pinned native extensions and jq
	scripts/simulator.sh native-assets

sim-install: ## Update the SAVED Paper Pro disk with local binaries and native assets
	@machine="$${REMARKABLE_FB2_STATE:-/var/tmp/remarkable-fb2}/eink-emulator/machines/paperpro"; \
		test -f "$$machine/machine.json" && test -f "$$machine/disk.qcow2" && test ! -L "$$machine/disk.qcow2" || \
		{ echo 'Missing saved Paper Pro. Run: scripts/simulator.sh setup ferrari' >&2; exit 1; }
	$(MAKE) dist native-assets
	scripts/simulator.sh install

verify-candidate: ## Check the staged candidate against HEAD and its recorded hashes
	bash scripts/package-checksums.sh candidate

build-qtwebapp: | runtime ## Build unmodified QtWebApp twice and check Paper Pro ELF requirements
	python3 -B -m scripts.sim.qtwebapp

qtwebapp-test: ## Exercise ARM64 uploads and concurrent commits against a recording controller
qtwebapp-browser-test: ## Connect Chrome picker and drop to the isolated ARM64 controller
qtwebapp-test qtwebapp-browser-test:
	$(MAKE) device DEVICE_PACKAGES="-p fb2-convert"
	@set -eu; mkdir -p target; work=$$(mktemp -d target/qt-upload.XXXXXX); \
		trap 'rm -rf "$$work"' EXIT; \
		($(DEV) bash scripts/sim/upload/build-validator.sh "$$work" "$(RELEASE)"); \
		if test "$@" = qtwebapp-browser-test; then \
			npm install --prefix "$$work" --ignore-scripts --no-audit --no-fund --no-save --package-lock=false playwright-core@1.66.1; \
			export NODE_PATH="$$PWD/$$work/node_modules"; \
		fi; \
		python3 -B -m scripts.sim.qtwebapp --test-upload "$$work" $(if $(filter qtwebapp-browser-test,$@),--browser)

stock-upload-test: ## Compare rejected FB2 and guest-converted EPUB on a disposable stock Paper Pro
stock-destination-test: ## Check stock EPUB placement across connections and overlapping uploads
stock-serialized-test: ## Serialize cooperating selections, uploads and prefetches on stock Paper Pro
stock-upload-test: STOCK_MODE := --stock-control
stock-destination-test: STOCK_MODE := --stock-destinations
stock-serialized-test: STOCK_MODE := --stock-serialized
stock-upload-test stock-destination-test stock-serialized-test:
	$(MAKE) device DEVICE_PACKAGES="-p fb2-convert"
	scripts/simulator.sh prepare
	@set -eu; mkdir -p target; work=$$(mktemp -d target/stock-upload.XXXXXX); \
		trap 'rm -rf "$$work"' EXIT; \
		($(DEV) cp $(RELEASE)/fb2-convert "$$work/"); \
		python3 -B -m scripts.sim.smoke_web $(STOCK_MODE) "$$work/fb2-convert"

web-test-existing: verify-candidate ## Test staged ARM64 binaries and web imports in a disposable guest
	scripts/simulator.sh prepare
	$(MAKE) native-assets
	python3 -B -m unittest discover -s tests -p 'integration_*.py'
	python3 -B -m scripts.sim.smoke_web

package-test-existing: verify-candidate ## Test the staged signed APK pair in a disposable guest
	scripts/simulator.sh prepare
	python3 -B -m scripts.sim.smoke_vellum

package-test: package-artifacts ## Build, sign and run the disposable APK lifecycle test
	$(MAKE) package-test-existing

## Vellum packaging and release
RECIPE := src/packages/remarkable-fb2/VELBUILD
# Use the same literal version parser as release-prep; never source VELBUILD on the host.
STEM := remarkable-fb2-$(shell python3 -B scripts/version.py show)
PKGREL := $(shell awk -F= '/^pkgrel=[0-9]+$$/ {print $$2; exit}' $(RECIPE))
ARCHIVE := dist/$(STEM).tar.gz
SOURCES := $(shell bash scripts/package-source.sh --list)

release-prep: ## Update changelog, Cargo versions and checksum from VELBUILD
	python3 -B scripts/version.py prepare

version-check: ## Validate the release against BASE=<commit>
	python3 -B scripts/version.py check --base "$${BASE:?Set BASE to the base commit}"

# Make 3.81 strips the trailing slash when dist/ doesn't exist, merging
# that directory rule with the phony dist recipe (and its Rust build).
dist/. dist/release/:
	mkdir -p "$@"

source-archive: $(ARCHIVE) ## Create the deterministic tarball (FORCE=1 to regenerate)

$(ARCHIVE): $(SOURCES) $(RECIPE) scripts/package-source.sh scripts/package.sh Dockerfile.package \
		compose.package.yaml $(if $(filter 1,$(FORCE)),force) | dist/. runtime
	$(PACKAGE) source-archive "$(@F:.tar.gz=)"

package package-artifacts: export SOURCE_COMMIT ?= $(shell git rev-parse HEAD)
package: | dist/. runtime ## Build and verify one signed ARM64 APK
	bash scripts/package-sign.sh check
	$(SIGN_PACKAGE) build

package-artifacts: | dist/. runtime ## Build and sign base and upgrade APKs from one compilation
	bash scripts/package-sign.sh check
	$(SIGN_PACKAGE) test-artifacts

ASSETS := $(addprefix dist/release/,package-build.txt $(STEM).tar.gz $(STEM)-r$(PKGREL).apk \
	$(STEM)-aarch64.tar.gz) $(wildcard dist/release/vellum-dev.rsa.pub dist/release/vellum-release.rsa.pub)

release-checksums: dist/release/SHA256SUMS ## Generate and verify the staged release manifest
	bash scripts/package-checksums.sh check $(notdir $(ASSETS))

dist/release/SHA256SUMS: $(ASSETS) Makefile scripts/package-checksums.sh | dist/release/
	bash scripts/package-checksums.sh write $(notdir $(ASSETS))
