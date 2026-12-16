# Redistribution review

On 16 December 2026 the owner confirmed the project's original authorship
and approved the [MIT License](../LICENSE) for the project code, service
and recipe ([issue #2](https://github.com/xxKRASHxx/reMarkable-fb2/issues/2)).
Copyright (c) 2026 Daniel Lisovoy. Both Cargo manifests and `VELBUILD` use
the SPDX identifier `MIT`. Third-party components retain their own terms.

## What ships

- The [recipe](../src/packages/remarkable-fb2/VELBUILD) installs `fb2d` and
  `fb2-convert` under `/home/root/.vellum/bin/`. It installs `fb2d.service`,
  the executable `native-register.sh`, its `native-folder.jq` resolver,
  `LICENSE`, `THIRD-PARTY-NOTICES.txt` and `COPYRIGHT-library.html` under
  `/home/root/.vellum/share/remarkable-fb2/`. The service and installation
  hooks are project code. vbuild also installs the OS re-enable hook under
  `hooks/post-os-upgrade/` and `LICENSE` and `SOURCES` under
  `licenses/remarkable-fb2/`, relative to `/home/root/.vellum/`.
  The binaries statically include third-party code.
- Vellum supplies `mount-utils` separately for `mount-rw` and `mount-restore`.
  `rmpp` and `remarkable-os` are virtual packages for compatibility checks.
  The OS supplies systemd and shell utilities. Vellum supplies
  [XOVI, its extensions, the broker, Librarian and jq](vellum.md#stable-package-index)
  as separate dependencies. Their binaries are not part of this APK.
- Exclude `device-files/`, test data, screenshots, guest images, the web
  adapter, `sim-register.sh`, simulator bootstrap and KOReader. The sample books
  are test/simulator inputs, not approved release assets. Do not distribute
  the checkout or all of `dist/` as a release archive.

## Rebuild and check the notices

From the repository root with the [development image](../README.md#development):

```sh
make notices
make test-notices
```

`make notices` copies `LICENSE` and generates `THIRD-PARTY-NOTICES.txt` and
`COPYRIGHT-library.html` in `dist/`. Keep all three with standalone binaries.
`make dist` includes these files. `make test-notices` checks the SPDX
identifiers, locked dependency list and recipe payload in a temporary
directory with placeholder binaries. It doesn't run installation hooks.

## Build and verify the release candidate

Run `make package-lint` and `make package` from a trusted checkout. The
[packaging service](../compose.package.yaml) has Docker socket access.
It uses [vbuild 0.0.39](https://github.com/Eeems/vbuild/tree/0.0.39) to
generate the APKBUILD and hooks, then runs Vellum's
[validation and lint scripts](https://github.com/vellum-dev/vellum/tree/ed63966a337ab027eecfa2df768383a2edd83c06/scripts).
`vbuild all` always asks Docker to pull `:main` for the daemon architecture.
The builder only supports amd64. [The wrapper](../scripts/package.sh)
therefore calls `abuild` in the same builder pinned by digest, explicitly
selecting `linux/amd64`. The recipe compiles both binaries from `Cargo.lock`
in the pinned Rust 1.100.1 image and regenerates their notices there.

`make package` verifies the development signature and compares the APK
payload against the build, including both static ARM64 binaries, notices,
hooks, license metadata and dependencies. It writes:

- `dist/aarch64/remarkable-fb2-0.1.0_alpha-r0.apk` and `dist/vellum-dev.rsa.pub`
- `dist/remarkable-fb2-0.1.0_alpha.tar.gz` and `dist/package-build.txt`
  with the command, tools, image identities and SHA-256 hashes

The private development key stays in
`~/.local/share/remarkable-fb2/package/.config/vbuild/`. Never distribute
it or use it for a public feed. The [simulator test](vellum.md#reproduce)
uses the release candidate and a separate test-only revision.

### Source and publication gate

[The source list](../scripts/package-source.sh) excludes the recipe, tests,
books, simulator and generated artifacts. The packaging image fixes the file
order, modes, owners and timestamps. After an intentional source change,
review the inputs and update `sha512sums` in `VELBUILD` using the packaging
image's GNU tar and gzip. For a mismatched archive the build stops before
compiling or signing. Don't substitute a GitHub-generated checkout archive.

The repository is private and the release URL doesn't exist yet. For local
builds, `vbuild gen` checks the public maintainer profile because its
anonymous homepage probe returns 404 for this project. The wrapper restores
the project URL in the generated APKBUILD and seeds the distfile cache with
the verified archive. Both the recipe and installed `SOURCES` retain the
intended release URL. **Before submission**, make the project page and exact
archive publicly accessible, then verify the unmodified recipe with an empty
cache, no credentials and the upstream build workflow. Local builds do not
prove anonymous fetching.

## Notice sources

[The generator](../scripts/notices.sh) uses the workspace's locked
`aarch64-unknown-linux-musl` graph. It copies upstream license, copyright and
notice files from Cargo's crates.io cache and records versioned source links.
Re-review these inputs after any dependency, feature, target or toolchain
change. File discovery cannot identify new obligations in source headers or
embedded assets.

For this lockfile, 57 external crates are reachable via normal edges without
procedural macros. The notices conservatively include nine more build-time
and macro crates. Dev-only and other-platform dependencies are excluded.
Most crates offer MIT or Apache-2.0 terms. In particular:

- `fb2epub` 0.4.1 includes its stylesheet under MIT. `epub-builder` 0.8.2
  includes EPUB templates under MPL-2.0. The notice tells recipients how to get
  the [unmodified source](https://static.crates.io/crates/epub-builder/epub-builder-0.8.2.crate).
  Verify the download against its `Cargo.lock` SHA-256 and keep that source
  available. If patched, provide the actual covered source including changes.
- `encoding_rs` requires the WHATWG BSD-3-Clause notice in addition to
  MIT or Apache-2.0. `unicode-ident` similarly requires Unicode-3.0.
  `zopfli` uses Apache-2.0 and `zlib-rs` uses Zlib. Preserve the upstream texts.

The static runtime is outside `Cargo.lock`. Rust 1.100.1 supplies the standard
library copyright report and license texts in `$(rustc --print sysroot)/share/doc/rust`.
For Rust upgrades, verify the [musl build scripts](https://github.com/rust-lang/rust/tree/20ddd01716a87c0fcf06ae4752d85a4abc15bcdf/src/ci/docker/scripts)
and LLVM submodule revision before changing the generator's pins. The files in
[`third-party/`](../third-party/) are unmodified copies of
[musl 1.2.5 COPYRIGHT](https://github.com/ifduyue/musl/blob/v1.2.5/COPYRIGHT),
[compiler-rt LICENSE.TXT and CREDITS.TXT](https://github.com/rust-lang/llvm-project/tree/0a5579eb649d3634a9c30ac873300cc2944fa070/compiler-rt)
and [libunwind LICENSE.TXT](https://github.com/rust-lang/llvm-project/blob/0a5579eb649d3634a9c30ac873300cc2944fa070/libunwind/LICENSE.TXT).
The generator adds the MIT credit from musl's AArch64
[`memcpy.S`](https://github.com/ifduyue/musl/blob/v1.2.5/src/string/aarch64/memcpy.S)
and [`memset.S`](https://github.com/ifduyue/musl/blob/v1.2.5/src/string/aarch64/memset.S)
headers (2012–2020) alongside the upstream Arm summary (1999–2019).
