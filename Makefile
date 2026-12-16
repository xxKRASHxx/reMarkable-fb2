.DEFAULT_GOAL := build
SHELL := /bin/bash
.PHONY: build test device notices test-notices dist package package-lint package-test \
	runtime docker-info dev dev-exec env stop run debug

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
PACKAGE := $(COMPOSE) -f compose.package.yaml run --rm --build package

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

stop:
	exec colima stop $(PROFILE)
else
runtime:
	@docker info >/dev/null

stop:
	$(COMPOSE) stop dev
endif

docker-info: runtime
	exec docker compose version
	exec docker buildx version
	exec docker info

dev: runtime
	@$(COMPOSE) up -d dev >&2

env: runtime
	$(COMPOSE) up -d --build dev

# scripts/dev.sh supplies shell-quoted arguments. Keep literal dollars intact.
dev-exec: dev
	@$(DEV) $(value DEV_COMMAND)

build: dev
	$(DEV) cargo build --locked --workspace

test: dev
	$(DEV) cargo test --locked --workspace

device: dev
	$(DEV) env CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld \
		cargo build --release --locked --target aarch64-unknown-linux-musl $(DEVICE_PACKAGES)

notices: dev
	$(DEV) bash scripts/notices.sh

test-notices: notices
	$(DEV) bash scripts/test-notices.sh

dist: device notices
	$(DEV) cp $(RELEASE)/fb2d $(RELEASE)/fb2-convert dist/

package: runtime
	$(PACKAGE) build

package-lint: runtime
	$(PACKAGE) lint

package-test: runtime
	$(PACKAGE) test-artifacts
	scripts/simulator.sh prepare
	exec python3 -B scripts/smoke-vellum.py

run: dev
	$(DEV) cargo run --locked -p $(PKG) -- $(FB2)

debug: build
	$(DEV) rust-lldb -o 'settings set target.disable-aslr false' -- \
		/var/tmp/remarkable-fb2/target/debug/$(PKG) $(FB2)
