# remarkable-fb2

Read a plain `.fb2` book in the built-in reMarkable reader. In the Paper Pro
simulator (3.27.1.0), `fb2d` converts the book to EPUB and a simulator-only
adapter adds it to **My files**. The daemon keeps the original separately.
Dropping the same book again preserves its reading position and pen marks.

Every simulator launch starts the [stock web interface](docs/simulator.md#stock-web-interface-over-serial).
Open the URL printed after `Stock web interface ready` (usually
<http://127.0.0.1:8088/>). Use **Import** for supported formats such as EPUB.
[FB2 upload through the web page](docs/simulator.md#usb-drag-and-drop-review-before-hardware)
is still a proposal. We haven't tested a physical tablet or cloud sync.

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

To open the original FB2 without conversion, try the separate
[KOReader experiment](docs/simulator.md#disposable-koreader-experiment)
on Paper Pro, reMarkable 2 or reMarkable 1. Its notes stay in KOReader.

## Development

Rust runs inside the [development image](Dockerfile). On Linux or Windows
under WSL, install Docker with Compose. On macOS, keep the checkout under
your home directory and set up Apple `container` once:

```sh
brew bundle
container system kernel set --recommended
```

From the repository root on either runtime:

```sh
make build
make test
make run PKG=converter FB2='device-files/SampleFB2.fb2 dist/sample.epub'
```

The converter uses [fb2epub 0.4.1](https://docs.rs/fb2epub/0.4.1/fb2epub/)
and refuses to overwrite an existing output. `make device` cross-compiles
both binaries for ARM64 Linux. `make package` also requires
[vbuild](https://github.com/Eeems/vbuild) on the host. The packaged service
[queues validated EPUBs](docs/simulator.md#inbox-and-job-state) without
registering them in **My files**.

## Stock simulator

`scripts/simulator.sh run` updates the saved [Paper Pro simulator](docs/simulator.md)
with the original [samples](device-files/). `scripts/simulator.sh files`
opens a disposable copy. Neither command converts FB2. The stock reader
opens the raw FB2 as a blank notebook.
