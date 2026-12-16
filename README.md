# remarkable-fb2

Read a plain `.fb2` book in the built-in reMarkable reader. On the Paper Pro
simulator (3.27.1.0), `fb2d` runs `fb2-convert` and registers the EPUB
in **My files** through Librarian. The daemon keeps
the original in a [private library](docs/simulator.md#private-library-and-recovery)
under the same UUID. Importing identical bytes again leaves the book, its
folder and its notes alone.

The earlier native demo verified reading and annotation in QEMU.
[Direct HTTP checks](docs/simulator.md#headless-web-check) verified nested
folder imports, two overlapping FB2 uploads and a retry after a lost reply
without creating a duplicate. The live browser-to-reader flow, physical
tablets and cloud sync remain untested.

## Try the native reader

Follow the [first-run instructions](docs/simulator.md#reproduce) to prepare
the emulator, build both binaries and download the pinned extensions. For
later sessions, run:

```sh
python3 scripts/sim-native.py
```

Wait for `Native import ready`, then open **The Tide Post** in **My files**.
**SampleEPUB** is the reference book. Press `T` for touch or `P` for pen.
Use the table of contents to jump between chapters. The sample's inline
links didn't navigate, and the default layout added a blank last page.
Closing QEMU discards the session, including notes.

## Import a book

- **Web:** Look for `FB2 enabled for Import and drop.` before opening the
  [printed localhost URL](docs/simulator.md#stock-web-interface-over-serial).
  Choose a folder, then use **Import** or drop a `.fb2` file. **Queued**
  means the guest accepted the file, not that the book is ready.
  **Verified at …** shows the current location. Uploading the demo FB2
  again returns its original UUID and leaves it in **My files**.
- **Local files:** Put books under [device-files/](device-files/) and run
  `scripts/simulator.sh files` for a disposable Paper Pro. With the
  [native prerequisites](docs/simulator.md#reproduce), the launcher stages
  files for the same inbox. `scripts/simulator.sh run` updates a **saved**
  instance. [Back it up first](docs/simulator.md#my-files). A later stopped
  refresh can move the [verified pristine legacy demo](docs/simulator.md#upgrading-the-legacy-demo)
  to Trash after its replacement is registered.
- **Mounted directory:** `fb2d --import-drive PATH` scans `PATH/Import/`
  once, without a browser. It never moves the source files. See the
  [simulated-drive example](docs/simulator.md#read-only-drive-import).
  Physical USB host, power and mounting support are unverified.

To open the original FB2 without conversion, try the separate
[KOReader experiment](docs/simulator.md#disposable-koreader-experiment)
on Paper Pro, reMarkable 2 or reMarkable 1. Its notes stay in KOReader.

## Trash, restore and permanent deletion

Moving or renaming a book leaves its private original under the same UUID.
On the Paper Pro simulator (3.27.1.0), Trash kept that UUID and Restore
returned the book to the root of **My files**. Permanent deletion left a
`<uuid>.tombstone` file. Its presence alone cannot prove that it belongs
to the current import, so `fb2d` never deletes originals automatically.

Only after independently confirming permanent deletion, stop `fb2d` and
back up the private library. Run `fb2d --root "$root" --confirm-deleted "$uuid" "$hash"`
with the same private root and any `--library` override used for import.
Use the UUID from the receipt filename `library/<uuid>.metadata` and the
full `sha256` value inside it. A sole regular `<uuid>.tombstone` can remain
and is never deleted. A symlink, hard-linked marker or any other native
remnant for that UUID [blocks cleanup](docs/simulator.md#private-library-and-recovery).
Successful cleanup removes the private original, link, receipt and
registration state so you can deliberately reimport the book.

## Development

Rust runs in a native [Docker Compose service](compose.yaml). On Apple
Silicon, run this once from the repository root:

```sh
brew bundle
```

Make starts the [remarkable-fb2 Colima profile](config/colima.yaml) on
demand. It uses Apple Virtualization, VirtioFS and Rosetta for amd64
packaging. The Docker socket and CLI configuration are scoped to this
profile. No Docker Desktop, plugin symlinks or changes to the default
Docker context are needed. On Linux or WSL, Make uses your existing Docker
engine with Compose and Buildx.

From the repository root:

```sh
make test
make test-notices
make run PKG=fb2-convert FB2='device-files/SampleFB2.fb2 dist/sample.epub'
make dist
```

`make docker-info` checks the engine and plugins. `scripts/dev.sh` opens
a shell; `scripts/dev.sh cargo check --locked` runs a single command.
The editor's Cargo shim uses the same checkout path and Docker volume for
builds and crate downloads. `make env` rebuilds the dev image. `make stop`
stops this project’s VM on macOS or the dev service on Linux.

The converter uses [fb2epub 0.4.1](https://docs.rs/fb2epub/0.4.1/fb2epub/)
and refuses to overwrite an existing output. `make device` cross-compiles
both binaries for ARM64 Linux (musl). `make dist` also copies them to `dist/fb2d`
and `dist/fb2-convert` for the simulator. Repeat it after Rust changes.

### Vellum packages

```sh
make package-lint
make package
make package-test
```

The [packaging service](compose.package.yaml) runs amd64
[vbuild](https://github.com/Eeems/vbuild) to build a signed ARM64 APK
under `dist/`. It starts sibling containers through the Docker socket,
so only run these targets from a trusted checkout. The signing key stays
outside the checkout under `~/.local/share/remarkable-fb2/package/`.
`make package-test` prepares the firmware base and tests package changes
in a disposable Paper Pro simulator, not the saved disk.

**Back up originals before `vellum purge`.** Ordinary removal preserves
the importer's private library. Purge deletes it, including original
FB2 files, queued jobs and receipts. See [Vellum](docs/vellum.md) for
the lifecycle checks and remaining release requirements.

The [packaged service](docs/simulator.md#inbox-and-job-state)
imports closed inbox submissions without a web session. It waits for
Xochitl to load the [Vellum extensions](docs/vellum.md); installing their
files alone doesn't activate XOVI.

## License

The project code is available under the [MIT License](LICENSE). Keep the
license and both third-party notice files with the binaries. See the
[redistribution review](docs/redistribution.md) for package contents and
how to regenerate and test the notices.
