# Script index

Run `make help` at the repository root. Plain `make` builds both Rust
binaries in debug mode. Follow [development setup](../README.md#development)
before running Docker targets.

## Host

- [simulator.sh](simulator.sh) checks host tools, prepares QEMU and firmware,
  and calls `python3 -B -m scripts.sim`. The [CLI](sim/__main__.py) selects
  the mode. [emulator.py](sim/emulator.py) prepares disks,
  [files.py](sim/files.py) stages local books and [demos.py](sim/demos.py)
  prepares the demos. [web.py](sim/web.py) relays HTTP over QEMU serial and
  serves the [browser callback](sim/web-import.js).
- `make test-host` discovers Python tests in [tests/](../tests/).
  `make test-node` runs the callback test directly. `make web-test-existing`
  runs native staging checks and [smoke_web.py](sim/smoke_web.py).
  `make package-test-existing` runs [smoke_vellum.py](sim/smoke_vellum.py).
  Both use [disposable guests](../docs/simulator.md#reproduce-a-failed-integration-check).
- `make release-prep` and `make version-check BASE=<sha>` call
  [version.py](version.py). The [workflows](../.github/workflows/) call
  [release.py](release.py) to transfer candidates, verify release files,
  publish to GitHub and prepare the [manual Vellum submission](../docs/vellum.md#submit-to-vellum).
- After `make package-artifacts`, run `make verify-candidate` to check
  `dist/package-build.txt` against `HEAD` and the files in `dist/` without
  starting a guest. Both guest tests run this check first.
  [package-checksums.sh](package-checksums.sh) also handles `make release-checksums`
  after `release.py stage` has assembled the release files in `dist/release/`.

## Docker

- [dev.sh](dev.sh) opens the Compose development shell or runs its arguments
  there. The editor's [Cargo shim](bin/cargo) calls it too.
- The [Makefile](../Makefile) and [package.sh](package.sh) use the same
  [source allowlist](package-source.sh). The [signer](package-sign.sh) checks
  inputs on the host and signs in an offline container. Packaging has Docker
  socket access, so use a trusted checkout. [notices.sh](notices.sh) collects
  licenses; [test-notices.sh](test-notices.sh) checks notices and APK contents.

## Guest and device

The launcher copies [guest helpers](sim/guest/) into the emulator.
`sim-register.sh` supplies demo paths. The packaged service calls
[native-register.sh](native-register.sh) with [native-folder.jq](native-folder.jq)
on the device. Keep the guest helpers and browser code out of the APK.

## Command changes

Use the command on the right from the repository root. See the [native
setup](../docs/simulator.md#reproduce), [KOReader downloads](../docs/simulator.md#disposable-koreader-experiment)
or [Vellum prerequisites](../docs/vellum.md#reproduce) for each mode.

- `python3 scripts/sim-native.py` → `scripts/simulator.sh native`
- `python3 scripts/sim-web.py` → `scripts/simulator.sh web`
- `python3 scripts/sim-fb2.py paperpro` → `scripts/simulator.sh koreader paperpro`
- `python3 -B scripts/smoke-web.py` → `python3 -B -m scripts.sim.smoke_web`
- `python3 -B scripts/smoke-vellum.py` → `python3 -B -m scripts.sim.smoke_vellum`
- `scripts/sim-install.sh` → `make sim-install`. This updates the **saved**
  Paper Pro. Shut it down and [back it up](../docs/simulator.md#my-files) first.
