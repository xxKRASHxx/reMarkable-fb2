# remarkable-fb2

Read a plain `.fb2` book in the built-in reMarkable reader on the Paper Pro
simulator (3.27.1.0). `fb2d` runs `fb2-convert` to make an EPUB, then uses
Librarian to register it in **My files**. The daemon keeps the original
in a [private library](docs/simulator.md#private-library-and-recovery)
under the same UUID. Importing the same bytes again leaves the book, its
folder and its notes alone.

In the earlier QEMU demo, we could read and annotate the converted book.
[Direct HTTP checks](docs/simulator.md#headless-web-check) covered nested
folder imports and two overlapping FB2 uploads. Retrying after a lost
reply didn't create a duplicate. We haven't tested the full import from
a live browser to the reader, physical tablets or cloud sync.

## Try the native reader

Follow the [first-run instructions](docs/simulator.md#reproduce) to prepare
the emulator, build both binaries and download the pinned extensions. For
later sessions, run:

```sh
scripts/simulator.sh native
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
  instance. [Back it up first](docs/simulator.md#my-files). Once the replacement
  is registered, a later refresh while the guest is stopped can move the
  [old demo](docs/simulator.md#upgrading-the-legacy-demo) to Trash if the
  updater verifies it's untouched.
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

Confirm permanent deletion independently before you start cleanup.
Then stop `fb2d` and back up the private library.
Run `fb2d --root "$root" --confirm-deleted "$uuid" "$hash"`
with the same private root and any `--library` override used for import.
Use the UUID from the receipt filename `library/<uuid>.metadata` and the
full `sha256` value inside it. If the only file left is a regular
`<uuid>.tombstone`, cleanup leaves it alone. A symlink, hard-linked marker
or any other native remnant for that UUID [blocks cleanup](docs/simulator.md#private-library-and-recovery).
Successful cleanup removes the private original, link, receipt and
registration state so you can deliberately reimport the book.

## Development

Start with `make help` from the repository root. The [script index](scripts/README.md)
maps commands to the host, Docker, emulator and tablet. For a pull request,
follow the [release guide](docs/releasing.md). Every ready PR, including a
docs change, needs release notes and an available version.

Rust runs in a native [Docker Compose service](compose.yaml). On Apple
Silicon, run this once:

```sh
brew bundle
```

Make starts the [remarkable-fb2 Colima profile](config/colima.yaml) on
demand. It uses Apple Virtualization, VirtioFS and Rosetta for amd64
packaging. The Docker socket and CLI configuration are scoped to this
profile. No Docker Desktop, plugin symlinks or changes to the default
Docker context are needed. On Linux or WSL, Make uses your existing Docker
engine with Compose and Buildx.

Use Python 3.11 or newer and install Node separately if needed. Run the
draft PR checks, then check the notices, convert the sample and stage
the emulator binaries:

```sh
make test
make test-host
make test-node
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
make package-test
```

The [packaging service](compose.package.yaml) runs amd64
[vbuild](https://github.com/Eeems/vbuild) to build a signed ARM64 APK
under `dist/`. It starts sibling containers through the Docker socket,
so only run these targets from a trusted checkout. `make package-test`
builds the candidates and tests installation through removal in a
disposable Paper Pro. To repeat the checks on the same files, use
`make package-test-existing`. See [Vellum](docs/vellum.md#reproduce) for
prerequisites and [redistribution](docs/redistribution.md) for signing.

A squash merge to `main` publishes the verified version as a GitHub
Release. While the repository is private, Vellum can't download the source
anonymously. A maintainer [submits the recipe separately](docs/vellum.md#submit-to-vellum)
after public access and hardware checks pass.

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
