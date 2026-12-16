# reMarkable FB2 handoff

16 December 2026 · Working tree based on [ea13b56](https://github.com/xxKRASHxx/reMarkable-fb2/commit/ea13b56) · Firmware 3.27.1.0

**Next: test the live browser picker and drop on a disposable Paper Pro.**
Direct HTTP already verified registration in the selected folder. Open the
browser-imported EPUB in **My files**, annotate it and check that the notes
and private original survive moves and restarts. The earlier QEMU reader
results below predate the shared inbox.

## Where to start

Follow [development setup](README.md#development) and the
[first-run instructions](docs/simulator.md#reproduce). Then run from the repo root:

```sh
make test
python3 -B scripts/test_sim_web.py
node scripts/test_web_import.js
make dist
scripts/simulator.sh native-assets
python3 -B scripts/test_sim_native.py
python3 scripts/sim-native.py
```

Wait for `Native import ready` and `Stock web interface ready`. Look for
`FB2 enabled for Import and drop.` before testing FB2 at the printed URL
(usually <http://127.0.0.1:8088/>). Expect **The Tide Post** from FB2
and **SampleEPUB** as the reference. Use another FB2 to test a new folder.
Repeat `make dist` after changing Rust: it runs `make device` and stages
both binaries. The launcher reads `dist/` without rebuilding.

Choose the right launcher:

- `scripts/simulator.sh files` opens a disposable Paper Pro with
  [device-files/](device-files/). With both ARM64 binaries and the pinned
  XOVI, Librarian and jq assets it stages local books for the inbox.
  `python3 scripts/sim-web.py` is a stock web control with a **Books** folder.
- **Debug: Paper Pro** and `scripts/simulator.sh run` update a **saved**
  disk. Use a copy for upgrade tests. After the guest imports the bundled
  `SampleFB2.fb2`, the [next stopped refresh](docs/simulator.md#upgrading-the-legacy-demo)
  makes a fresh backup and moves only its verified pristine legacy Notebook
  to Trash. It checks the old manifest, source hash, receipt, private bytes,
  link and replacement EPUB. Edited, moved or uncertain entries keep their
  manifest records. Seed history prevents re-adding a deleted demo.
- `python3 scripts/sim-fb2.py paperpro` runs the separate KOReader experiment.
  It opens the original FB2, but reading state and notes stay in KOReader.
  Xochitl, reMarkable's native app, treats raw FB2 as a notebook. That's why
  we chose EPUB for the native reader.

## Import path

**Inbox.** Producers atomically publish a directory containing `payload`
and `metadata.json` under `~/.local/share/remarkable-fb2/inbox/`.
[fb2d](src/fb2d/queue.rs) deduplicates active and archived books by
source SHA-256. It runs [fb2-convert](src/fb2-convert/main.rs) (`fb2epub`
0.4.1) only for FB2. The [drive adapter](src/fb2d/drive.rs) reads an
already mounted `Import/` tree once with `--import-drive PATH`. See the
[browser-free test](docs/simulator.md#read-only-drive-import).

**Registration.** The [Librarian adapter](scripts/native-register.sh)
handles EPUB and PDF. It refuses RMDOC because Librarian 0.4.0 uses
`unzip -o` with an embedded UUID and could overwrite an existing book.
Stock RMDOC web uploads are unaffected.
The [packaged service](src/packages/remarkable-fb2/fb2d.service)
waits for Xochitl and Librarian before starting a registration. See
[Vellum activation and testing](docs/vellum.md). `make package` stages the
binaries, registrar, folder resolver, service, [MIT license and third-party
notices](docs/redistribution.md) with the recipe. APK creation requires `vbuild`
on the host.

**Recovery.** Look for `library/<uuid>.metadata` in the private root, not
an ongoing `jobs/<hash>/` entry. FB2 also leaves a byte-identical `.fb2`
and a `.epub` symlink to Xochitl. `registered` records a successful adapter
reply pending verification. Legacy `imported.uuid` jobs migrate only after
verification. If `registering` remains without a verified result, do not
replay the request. Follow the [recovery checks](docs/simulator.md#private-library-and-recovery).

On Paper Pro 3.27.1.0, Trash and restore kept the same UUID. Restore put
the nested EPUB at root. Permanent deletion left a 24-byte timestamp in
`<uuid>.tombstone`. There is no automatic cleanup. Neither a marker nor a
missing link proves deletion. Only after independently confirming permanent
deletion, use `--confirm-deleted UUID SHA256`. The command leaves a sole
regular tombstone untouched and refuses linked markers or any other native
remnants for that UUID.

**Web.** The [temporary page change](scripts/web-import.js) captures the
folder and sends `.fb2` through the existing `/upload` relay. Browser
conversion and a separate endpoint are not needed. Native web uploads
stay on the stock path. Queued and verified responses are different.
[web-guest.sh](scripts/web-guest.sh) configures isolated guest loopback;
[sim-web.py](scripts/sim-web.py) relays requests over QEMU serial to localhost.
Concurrent sessions pick different ports. The printed `nc -U` console command
pauses web access until `exit`. The relay caps multipart bodies at 15 MiB.
This tests Xochitl, not physical USB networking.

## Verification and limitations

- [Vellum dependency check](docs/vellum.md): `python3 -B scripts/smoke-vellum.py`
  installed the stable packages including Librarian 0.4.0-r0 on a fresh
  Paper Pro 3.27.1.0. The staged service converted FB2 before broker
  startup and imported it without the web interface. After a duplicate and
  restart, the receipt and Xochitl listing agreed on the UUID in
  `Vellum/Harbour`. This tested `package()` output, not APK installation.
- All 35 Rust tests passed, and both ARM64 musl binaries built. Coverage
  includes Cyrillic UTF-8 and Windows-1251, chapter targets, notes, covers,
  1,024 illustrations, malformed files, duplicate sources, drive removal,
  interrupted jobs, migration and explicit cleanup. Registration and
  lifecycle unit tests use a mock library.
- All 16 Python web tests passed. The Node web adapter check also passed
  when run separately with `node scripts/test_web_import.js`.
- All 20 native host tests passed, including broker failures, restarts,
  deferred retirement on scratch ext4 images, backup failure, annotation
  protection and deleted samples. No saved simulator disk was used.
- [Web-off drive check](docs/simulator.md#read-only-drive-import): a disposable
  Paper Pro booted from a scratch install with both USB interfaces reporting
  `NO-CARRIER`. Two scans of a simulated drive created `Offline/Fiction/Test`
  once, recognized a renamed demo at root and left `jobs/` empty. Source
  and archived FB2 hashes matched.
- [Headless Paper Pro HTTP checks](docs/simulator.md#headless-web-check):
  a new FB2 went to a nested folder after a root listing. The duplicate demo
  FB2 kept its root UUID. A stock EPUB uploaded separately returned 201
  without a UUID; the listing showed a new document.
- [Two-client smoke test](docs/simulator.md#concurrent-fb2-uploads-and-a-lost-reply):
  `python3 -B scripts/smoke-web.py` launches and discards its own guest.
  Two overlapping FB2 uploads kept their respective parents despite
  interleaved listings. After one client dropped its response, the book
  was already listed. Retrying returned the same UUID without another EPUB.
- Earlier [Paper Pro demo](https://github.com/xxKRASHxx/reMarkable-fb2/commit/1c68c08):
  live registration, reflow, contents navigation, reading position
  and [pen marks after reopening](docs/spike-artifacts/native-reopen.png) worked.
  Inline chapter links didn't navigate, and the sample had a blank final page.
  [QEMU timings](docs/simulator.md#emulator-measurements) are not hardware benchmarks.
- Paper Pro, reMarkable 1 and 2: a web-uploaded EPUB retained its UUID after
  reboot on isolated test disks. Paper Pro Move doesn't boot in this emulator.
  Native Rust conversion was tested on Paper Pro only.

## Remaining disposable checks

1. Try mixed picker/drop selections and navigation in actual browser tabs.
   Check concurrent **stock** uploads separately: unlike the FB2 relay,
   Xochitl's native route has no explicit parent field.
2. Confirm one native payload, one resolving private link, one original
   and one receipt. Repeat through a different source and check the UUID,
   location, reading position and notes after restart, Trash and restore.
3. Interrupt conversion, registration and archive publication. Check
   recovery without a second registrar call. Test deletion and deliberate
   reimport only on a disposable copy with independently verified deletion.

Keep experiments in disposable guests. [Get approval](docs/simulator.md#usb-drag-and-drop-review-before-hardware)
before touching a physical tablet, exposing a new upload endpoint or changing
sync. No hardware or cloud sync tests have been run.
