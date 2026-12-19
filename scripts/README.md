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
  `make test-node` runs the relay callback test and six isolated tests of
  [native-import.js](sim/native-import.js). See the [optional pinned page
  test](../docs/simulator.md#isolated-javascript-test) for the seventh.
  These checks mock HTTP. For the browser run, use `make qtwebapp-browser-test`.
- `make web-test-existing` runs native staging checks and
  [smoke_web.py](sim/smoke_web.py).
  `make package-test-existing` runs [smoke_vellum.py](sim/smoke_vellum.py).
  Both use [disposable guests](../docs/simulator.md#reproduce-a-failed-integration-check).
- `make stock-upload-test` runs the [stock upload control](../docs/simulator.md#stock-upload-control-without-librarian)
  in a disposable guest. It builds the converter separately and uses
  [smoke_web.py](sim/smoke_web.py) without the host relay or native extensions.
- `make stock-destination-test` runs the [stock destination check](../docs/simulator.md#stock-destination-check)
  in a fresh guest. It exits nonzero on a wrong parent. On 3.27.1.0,
  four of eight EPUBs landed in the wrong folder despite HTTP 201.
- `make stock-serialized-test` [serializes cooperating clients](../docs/simulator.md#serialized-stock-uploads)
  from folder reselection through the upload response in a disposable guest.
  It checks contention with a prefetch, missing selection and lost reply.
  Independent stock clients don't share this test lock.
- `make release-prep` and `make version-check BASE=<sha>` call
  [version.py](version.py). The [workflows](../.github/workflows/) call
  [release.py](release.py) to transfer candidates, verify release files,
  publish to GitHub and prepare the [manual Vellum submission](../docs/vellum.md#submit-to-vellum).
- After `make package-artifacts`, run `make verify-candidate` to check
  `dist/package-build.txt` against `HEAD` and the files in `dist/` without
  starting a guest. Both `-existing` tests run this check first.
  [package-checksums.sh](package-checksums.sh) also handles `make release-checksums`
  after `release.py stage` has assembled the release files in `dist/release/`.

### USB folder check (host only)

To run the four [destination tests](../tests/test_native_destination.js)
alone, use the [pinned page command](../docs/simulator.md#isolated-javascript-test)
with `node tests/test_native_destination.js --stock-stdin` as the last
stage. They run the stock store and request queue with mocked HTTP.
See the [request traces](../docs/simulator.md#folder-selection-and-prefetch)
for why the last listing doesn't reliably identify the selected folder.

Keep FB2 disabled for stock. The pinned [QtWebApp handler](https://github.com/reMarkable/qtwebapp/blob/b8e79f0f7b4aefd64b0f6a4b28a659a26cc96713/QtWebApp/httpserver/httprequesthandler.h#L40-L42)
receives a request and response, with no guarantee of an atomic parent check.
Neither a listing nor the recorder's lock binds a parent to the
[stock upload](../docs/simulator.md#stock-upload-comparison). Before replacing
the recorder, require a controller operation that imports into the selected,
still-valid folder or refuses without creating a document. Without it, reject
before handoff, even for root. Never retry an uncertain outcome.

## Docker

- `make build-qtwebapp` [builds the library twice](../docs/simulator.md#unmodified-qtwebapp-build-control)
  and checks the stock library mapping in a disposable guest.
  `make qtwebapp-test` runs the [standalone ARM64 test](../docs/simulator.md#isolated-arm64-upload-test)
  and [concurrent destination checks](../docs/simulator.md#destination-aware-recording-controller).
  The [test controller](sim/upload/controller.h) stores records in memory
  in an offline Docker container, without firmware or Xochitl.
- `make qtwebapp-browser-test` connects [local Chrome](../docs/simulator.md#connected-chrome-and-arm64-fixture)
  to that recorder. It reads the pinned JavaScript from the prepared
  firmware image and includes both Node suites and the ARM64 tests.
  The folder listings are synthetic. No USB session or guest runs.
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
