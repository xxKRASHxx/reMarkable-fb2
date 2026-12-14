FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    CARGO_HOME=/opt/cargo \
    RUSTUP_HOME=/opt/rustup \
    CARGO_TARGET_DIR=/var/tmp/remarkable-fb2/target \
    ZIG_GLOBAL_CACHE_DIR=/opt/zig-cache \
    PATH=/opt/cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        build-essential \
        lldb \
        pkg-config \
        xz-utils \
        sudo \
        passwd \
        systemd \
        systemd-sysv \
    && rm -rf /var/lib/apt/lists/*

RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
        | sh -s -- -y --default-toolchain 1.100.1 --profile minimal --component rustfmt,clippy \
    && rustup target add aarch64-unknown-linux-musl \
    && cargo install --locked cargo-zigbuild \
    && find /opt/rustup/toolchains -path '*/lib/rustlib/etc/rust-lldb' -type f -exec ln -sfn {} /opt/cargo/bin/rust-lldb \; \
    && if [ ! -f /opt/cargo/bin/rust-lldb ]; then \
         find /opt/rustup/toolchains -path '*/bin/rust-lldb' -type f -exec ln -sfn {} /opt/cargo/bin/rust-lldb \; ; \
       fi \
    && test -f /opt/cargo/bin/rust-lldb \
    && mkdir -p /opt/zig-cache /var/tmp/remarkable-fb2/target \
    && chmod -R a+rwX /opt/cargo /opt/rustup /opt/zig-cache /var/tmp/remarkable-fb2/target

# Apple container machine boots /sbin/init. Docker Compose overrides the command.
