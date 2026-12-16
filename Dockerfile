FROM rust:1.100.1-slim-bookworm@sha256:e7e97f5b70b6b2ddad4aa07a235d2cf56863618ea254483aebf9e93fbac6f3bc

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        lldb \
        pkg-config \
        python3 \
    && rm -rf /var/lib/apt/lists/*

RUN rustup component add rustfmt clippy \
    && rustup target add aarch64-unknown-linux-musl \
    && test -s "$(rustc --print sysroot)/share/doc/rust/COPYRIGHT-library.html"

# Compose runs as the host UID. Keep its writable caches in a Docker volume.
ENV HOME=/var/tmp/remarkable-fb2/home \
    CARGO_HOME=/var/tmp/remarkable-fb2/cargo \
    CARGO_TARGET_DIR=/var/tmp/remarkable-fb2/target
RUN install -d -m 1777 "$HOME" "$CARGO_HOME" "$CARGO_TARGET_DIR"

# Bookworm's LLDB looks outside the directory containing its Python bindings.
ENV PYTHONPATH=/usr/lib/llvm-14/lib/python3.11/dist-packages
