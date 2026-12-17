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
  adapter, `sim-register.sh`, simulator bootstrap and KOReader. The sample
  books are for tests and the simulator only. They aren't approved for
  release. Don't distribute the checkout or all of `dist/` as a release archive.

For a GitHub Release, [the publisher](../scripts/release.py) accepts only
the following six assets. Substitute the literal `pkgver` for `<tag>` and
the APK revision for `<revision>`:

- `remarkable-fb2-<tag>-r<revision>.apk` and `vellum-release.rsa.pub`
- `remarkable-fb2-<tag>.tar.gz`, the exact source archive named by the recipe
- `remarkable-fb2-<tag>-aarch64.tar.gz`, containing both executables,
  `LICENSE`, `THIRD-PARTY-NOTICES.txt` and `COPYRIGHT-library.html`
- `package-build.txt` and `SHA256SUMS`

Keep release notes in the release description. Don't publish the candidate
tar, upgrade APK, test fixtures, private keys, firmware or disks.
[Export rules](../.gitattributes) exclude fixtures from Git's own tag
archives. Those archives still differ from the recipe's source tarball.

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
`vbuild all` always asks Docker to pull `:main` for the daemon's architecture,
but the builder supports only amd64. [The wrapper](../scripts/package.sh)
calls `abuild` directly in that builder, pins the image by digest and
selects `linux/amd64`. The recipe compiles both binaries from `Cargo.lock`
in the pinned Rust 1.100.1 image and regenerates their notices there.

`make package` builds one candidate. `make package-artifacts` uses the same
compiled binaries to package both the candidate and the next APK revision
for the [upgrade test](vellum.md#reproduce).
The [signer](../scripts/package-sign.sh) signs the control data in a separate
container without network access. Packaging verifies the APK signature and
compares both static binaries, notices, hooks, license metadata and dependencies
against the build. Look for the candidate under `dist/aarch64/` and the
matching public key, source archive, binaries, notices and `package-build.txt`
in `dist/`.

Compare `SOURCE_COMMIT`, tool versions, pinned image digests, source hash
and unsigned payloads from clean builds of the same commit. Check the
hashes of both binaries and the notice files before comparing signatures.
Different keys change the signed APK hash. The local development key stays
in `~/.local/share/remarkable-fb2/package/.config/vbuild/`. PRs and manual
dry runs use disposable keys (`vellum-dev.rsa.pub`). Don't trust either
kind of key for an official release. Follow the [release verification steps](releasing.md#verify-a-release)
to check the protected key and downloaded assets.

### Source and publication gate

[The source list](../scripts/package-source.sh) excludes the recipe, tests,
books, simulator and generated artifacts. The packaging image fixes the file
order, modes, owners and timestamps. After an intentional source change,
review `bash scripts/package-source.sh --list`, run `make release-prep`
and compare the archive contents with that allowlist:

```sh
tag=$(python3 -B scripts/version.py show)
tar -tzf "dist/remarkable-fb2-$tag.tar.gz"
shasum -a 512 "dist/remarkable-fb2-$tag.tar.gz"
```

Check that `sha512sums` in `VELBUILD` matches the new archive before
committing. The build stops before compiling or signing on a mismatch.

The repository is private, so `vbuild gen` gets a 404 when it checks the
project homepage without credentials. For local builds, the wrapper points
that check at the maintainer's public profile. It restores the project URL
in the generated APKBUILD and puts the verified archive in the distfile
cache. Both the recipe and installed `SOURCES` retain the intended release URL.

Before [submitting to Vellum](vellum.md#submit-to-vellum), confirm that
the project and the exact archive are public. Download the archive without
credentials, verify its SHA-512 and build the unmodified recipe with an
empty cache. A local build or private GitHub Release can't prove the download
works without credentials.

## Notice sources

[The generator](../scripts/notices.sh) uses the workspace's locked
`aarch64-unknown-linux-musl` graph. It copies upstream license, copyright and
notice files from Cargo's crates.io cache and records versioned source links.
Review these inputs again whenever a dependency, feature, target or toolchain
changes. Check source headers and embedded assets by hand. The generator
can't detect new obligations there.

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
