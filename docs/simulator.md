# Simulator

[eink-emulator](https://github.com/katadelos/eink-emulator) boots reMarkable
firmware in QEMU. The default instance is Paper Pro (`ferrari`) on 3.27.1.0.
Every supported simulator launch includes the [stock web interface](#stock-web-interface-over-serial)
over QEMU's serial port. Wait for `Stock web interface ready` and open the
printed URL (normally <http://127.0.0.1:8088/>). There is no Wi-Fi, physical
USB networking, cloud sync or firmware update service.

## Setup

On macOS, run `brew bundle` from the repository root, then:

```sh
scripts/simulator.sh run
```

The first run downloads firmware, builds QEMU and creates the instance.
Later runs reuse the disk under `/var/tmp/remarkable-fb2/eink-emulator/machines/`.
Use `scripts/simulator.sh list` to see saved instances. Pass `rm1` or `rm2`
after `run` to select another model. Paper Pro Move does not boot here.

## My files

`scripts/simulator.sh setup` and `scripts/simulator.sh run` automatically copy
folders and `.pdf`, `.epub`, and `.fb2` files from [device-files/](../device-files/)
into **My files** on reMarkable 1, reMarkable 2, and Paper Pro. This includes
the editor's simulator Build and Debug actions. `scripts/sim-install.sh` copies
the same files when installing `fb2d` on Paper Pro. Hidden entries and symlinks
are skipped.

Close the simulator before refreshing its saved disk. Unchanged books keep
their reading position and notes. Replaced or removed sample books go to
Trash. Books created on the tablet stay in place. The first update saves
the previous disk as `disk.before-device-files.qcow2` beside `disk.qcow2`.

For an isolated session, run `scripts/simulator.sh files` or select
**Debug: Paper Pro (temporary)**. This starts a separate Paper Pro with
only the host samples. Closing the window discards the session and its notes.

The samples share the text, illustrations, and links of *The Tide Post*.
The PDF has five pages; the EPUB reflows according to reader settings.
The stock launcher stages the original FB2. It does not convert it or
substitute a PDF.

## Stock reader check (Paper Pro, 3.27.1.0)

In `scripts/simulator.sh files`, tap each sample, dismiss any first-use tips,
then close it. The [EPUB](spike-artifacts/native-fb2/stock-epub.png) and
[PDF](spike-artifacts/native-fb2/stock-pdf.png) both displayed the story and
lighthouse. `SampleFB2.fb2` opened a [blank writing surface](spike-artifacts/native-fb2/stock-fb2.png).
On loading the library,
Xochitl logged `Read fileType is undefined, falling back to Notebook` for
`d44339ba-ac59-53d8-b46a-9a6752dd3a21`. Tapping it logged `Factory: unknown
key ''` and `no renderer possible for file type:`. After closing, `.content`
said `notebook` instead of `fb2`. No native FB2 handler was identified.

To compare in the guest before opening and after closing:

```sh
cd /home/root/.local/share/remarkable/xochitl
grep fileType *.content
sha256sum *.epub *.fb2 38dc4ee9-7436-50ba-8c2f-728aca36f7c3.pdf
journalctl -b -u xochitl --no-pager | grep -Ei 'fileType|unknown key|no renderer'
```

All three original files matched `shasum -a 256 device-files/*` both times:

```text
0fc036c2e1de22f9df7591d4363d1cbb6c7dd7984d0e93199297eb48ca21fe6c  SampleEPUB.epub
1c8aea240cac775ae71e61ccf6c579730ef73b7898890793fef0d83e0dbb6f39  SampleFB2.fb2
72f2cec39269a341eea2ac7c0ea85aae9540e6fe72fb022992e924b7fd65cde7  SamplePDF.pdf
```

## Disposable native import

On Paper Pro 3.27.1.0 the stock reader opened an EPUB converted from
`SampleFB2.fb2`. It retained pen marks and reading position after a repeat
drop. Use the native table of contents to change chapters: the inline
chapter links didn't work in this test.

### Reproduce

Set up the [development environment](../README.md#development) and install
`gh` and `tar`. If you haven't prepared Paper Pro yet, run
`scripts/simulator.sh files` once and close the stock window. This prepares
the firmware base without refreshing the samples on a saved disk.

From the repository root:

```sh
make device
release=/var/tmp/remarkable-fb2/target/aarch64-unknown-linux-musl/release
scripts/dev.sh cp "$release/fb2d" dist/fb2d
scripts/dev.sh cp "$release/converter" dist/fb2-converter
mkdir -p target
gh release download v19-23052026 -R asivery/rm-xovi-extensions -p xovi-aarch64.tar.gz -D target --skip-existing
gh release download v0.4.0 -R rmitchellscott/rm-librarian -p librarian-aarch64.so -D target --skip-existing
python3 scripts/sim-native.py
```

After changing Rust code, repeat `make device` **and both copy commands**.
The [launcher](../scripts/sim-native.py) reads `dist/` without rebuilding.
It checks the extension hashes and
builds a temporary disk from the firmware base. It taps empty space during
startup to avoid an idle freeze. Wait for `Native import ready` before
using the display. The printed directory contains `console.log`, a serial
socket (`nc -U "$work/console"` with `work` set to that directory) and
`qmp.sock`. Type `exit` to give the serial port back to the web interface.
`--headless` uses these same sockets without a window.

The [guest script](../scripts/native-guest.sh) restarts Xochitl **once**
with a `/run` override for XOVI, its message broker and
[Librarian 0.4.0](https://github.com/rmitchellscott/rm-librarian/blob/v0.4.0/src/main.cpp).
No AppLoad, QML patch or KOReader is active. It registers the reference EPUB
twice through the adapter and checks for the same UUID. A runtime systemd
service runs `fb2d`. Renaming `.sample.part` to `SampleFB2.fb2` inside the
private inbox publishes the source. Expect exactly **SampleEPUB** and
**The Tide Post** in My files, both EPUBs. The latter display name is set
by the harness for this fixture; other drops get a hash-based name.

- `python3 scripts/sim-native.py --reference-only` exercises live
  registration without Rust binaries.
- `python3 scripts/sim-native.py --offline dist/sample.epub` stages the
  [CLI output](../README.md#development) and the reference **before boot**. This stock rendering
  control has no extensions, daemon or live import. Both the live and
  preboot copies displayed the lighthouse and reported six pages.
- **Rollback:** close the window or run
  `python3 /var/tmp/remarkable-fb2/eink-emulator/scripts/eink-qmp.py --socket "$work/qmp.sock" quit`
  to discard everything. For an in-session comparison, close the book and
  run `~/native/native-guest.sh stock` in the guest. This stops the service,
  removes its unit and the override, and restarts stock Xochitl. We verified
  zero XOVI mappings in `/proc/$(pidof xochitl)/maps` and reopened the same
  annotated page. The books remain until the disposable guest exits.

### Inbox and job state

The [packaged service](../src/packages/remarkable-fb2/fb2d.service) runs
`fb2d` without a registrar. It only queues EPUBs. The disposable launcher
adds `--registrar` to publish them through Librarian. Neither service
listens on the network. `scripts/sim-install.sh` copies only the daemon
binary and stock samples to a saved disk; it doesn't set up native import.

To repeat the sample drop, run these commands **inside the live guest**
after `Native import ready`:

```sh
root=$HOME/.local/share/remarkable-fb2
job=$root/jobs/$(cat /run/native-import)
cp "$job/original.fb2" "$root/staging/repeat.part" &&
  mv "$root/staging/repeat.part" "$root/inbox/repeat.fb2"
journalctl -b -u native-fb2d -o short-precise --no-pager
```

Publish a closed file by renaming it on the same filesystem to a unique
name ending in lowercase `.fb2`. Never write directly to a final name:
the running daemon watches for renames, but the startup scan assumes all
final names are complete. The daemon processes one book at a time. It
requires `sha256sum`, a private root (`0700`) and a sibling `fb2-converter`
unless `--converter` specifies another path.

- `jobs/<source-sha256>/` holds `original.fb2`, validated `book.epub` and,
  after registration, `imported.uuid`. Changing the filename doesn't create
  another job. Changing the source bytes creates a new one.
- Empty inputs and files over 64 MiB go to `rejected/`. Worker output is
  limited to 128 MiB per file. The default timeout is 120 seconds per worker.
- Check `error.txt` for the attempt count and last failure. Conversion
  failures get up to three attempts. A registrar can return exit code 75
  to confirm that nothing was imported and allow a retry. If `registering`
  remains without a receipt, [reconcile the result](#reading-and-recovery-checks)
  before retrying. A repeat drop won't override that hold.

### Reading and recovery checks

1. Open **The Tide Post** and dismiss the tips. Page overview showed
   [five illustrated chapters and a blank sixth page](spike-artifacts/native-pages.png).
   The `.content` metadata contained *The Tide Post* and *Mira Reed*. The
   five native table-of-contents entries targeted pages 1–5. Selecting
   *The blue envelope* opened page 2. Touching *Next chapter* didn't
   navigate, including at larger text size. Xochitl's generated cache used
   `/S /URI` for relative destinations like `section_003.xhtml#s2` instead
   of page jumps. All twelve internal links and one external URL were
   present as URIs; we didn't follow the external URL.
2. After opening a chapter, use **… → Text settings**, choose the largest
   size and save. Confirm the warning that changing layout may misalign
   annotations. `textScale` changed from 1 to 2 and `pageCount` from 6 to
   10. With `T`, swipe to *A road in the sea* on page 4. With `P`, underline
   the title and draw a check mark. Close the book.
3. [Repeat the drop](#inbox-and-job-state), wait for `duplicate` in the journal, then
   [reopen the book](spike-artifacts/native-reopen.png). It resumed on page
   4 (`lastOpenedPage: 3`), with both strokes. The UUID, EPUB, original FB2
   and ink file hashes stayed unchanged. This tests notes **after** reflow,
   not alignment across subsequent layout changes.

```sh
root=$HOME/.local/share/remarkable-fb2
job=$root/jobs/$(cat /run/native-import)
lib=$HOME/.local/share/remarkable/xochitl
uuid=$(cat "$job/imported.uuid")
sha256sum "$job/original.fb2" "$job/book.epub" "$lib/$uuid.epub" "$lib/$uuid"/*.rm
```

We also exercised these failures, in disposable guests only:

- A truncated `<FictionBook>` failed three attempts and retained the source
  and `error.txt` without an EPUB. The daemon continued accepting drops.
- A test converter wrote eight partial bytes and paused. Killing that
  transient service and starting the normal one discarded scratch output
  and imported the second book once without restarting Xochitl.
- A test registrar paused after Librarian returned a UUID. Killing its
  service before `imported.uuid` was committed left `registering` intact.
  Restart and re-drop did **not** import again. This state needs manual
  reconciliation. With the daemon stopped we matched `registrar.stdout`
  against the native EPUB bytes and the [adapter](../scripts/native-register.sh)
  result before moving aside the intent in the private job directory.
  Restart recorded the same UUID, with no additional broker import.
  Don't clear an uncertain intent or assume a filename proves identity.

The adapter assumes one writer and a tiny, fresh library. It looks for a
unique byte match to the **retained** EPUB, checks its companion files and
uses a per-source request marker. Fresh conversions needn't be byte-identical.
Only Librarian's `importDocument` performs live registration. That extension
itself creates files and queues library notifications; it isn't an official
transactional importer. A UUID alone doesn't prove the UI loaded the book.

### Emulator measurements

Two ARM64 release runs in QEMU, not hardware benchmarks. For the 45,907-byte
sample, `busybox time -v ~/native/fb2-converter "$job/original.fb2" /tmp/bench.epub`
in a fresh guest measured 0.08 s and 7,168–7,200 KiB peak RSS on a separate
warm conversion. The daemon's `/proc/$(pidof fb2d)/status` showed a 736 KiB
`VmHWM` excluding workers. The registered EPUBs were 33,581 and 33,583 bytes.
Guest journal time from `watching` to `imported` was 1.09 and 0.78 s,
including queueing and registration. Separately, the first reader open
took about 1.32 s from `EntityOpen::open` to the first logged page load,
producing a 352,136-byte native pagination cache. That's a first-page proxy,
not a measurement of full display refresh or total UI memory.

## Stock web interface over serial

**Debug** and `scripts/simulator.sh run` start a saved guest. Web uploads
persist there. The temporary **Debug** action, `scripts/simulator.sh files`,
`sim-native.py`, `sim-fb2.py` and `sim-web.py` use disposable disks. Closing
QEMU stops that guest's server. Build, setup and list don't start a guest.

The server binds only to `127.0.0.1`. Concurrent sessions use the next free
port starting at 8088. To require a specific port, set
`REMARKABLE_FB2_WEB_PORT=9000` before launch or use `--port` with `sim-web.py`.
An explicitly selected port must be free. The launcher prints the URL
without opening a browser. Web access does not enable FB2 conversion.

For a standalone test with a prepared Paper Pro firmware base, run
`python3 scripts/sim-web.py` and open the printed URL. In **Books**,
click **Import** and choose `device-files/SampleEPUB.epub`. Check for
**The Tide Post** in that folder on the simulator. Closing QEMU stops the
relay and discards this guest, its uploads and its notes.

The [guest script](../scripts/web-guest.sh) gives the isolated loopback
interface the name `usb0` and address `10.11.99.1` before restarting Xochitl.
On saved simulator disks the launcher stages `/home/.sim-web.sh` and enables
`WebInterfaceEnabled` in the guest settings. The link itself is temporary.
The [host relay](../scripts/sim-web.py) forwards web assets, listings, uploads
and downloads over the serial console. Xochitl serves the page and processes
imports. The relay doesn't require XOVI, Librarian, an FB2 converter or
a physical USB connection. Use small books: requests are serialized, the relay caps multipart
bodies at 15 MiB, and the page times out after 30 seconds. Check the library
before retrying a timed-out upload.

On 3.27.1.0, listing **Books** and then sending an EPUB with no parent field
returned HTTP 201 and `{"status":"Upload successful"}`. The subsequent
listing showed a new EPUB with the **Books** parent ID. The response body
didn't include its UUID. This verifies one sequential import, not what
happens when multiple tabs or concurrent uploads change folders.

## USB drag-and-drop: review before hardware

To reproduce the **static check** of Paper Pro 3.27.1.0, use `debugfs`
read-only on `firmware/remarkable-paper-pro/rootfs.img` in the prepared
emulator. Inspect `/usr/share/remarkable/webui/index.html`, then its
`assets/index.js` (`93b539f7163759a555263636376c045d2823372dd632cc4ff7f725723736a49b`
SHA-256). Search the bundle for `Nothing to upload`, `FormData` and
`/documents/`. For example, from the emulator directory:

```sh
image=firmware/remarkable-paper-pro/rootfs.img
debugfs -R 'cat /usr/share/remarkable/webui/assets/index.js' "$image" |
  rg -o '.{0,120}(Nothing to upload|FormData|/documents/).{0,350}'
debugfs -R 'cat /usr/bin/xochitl' "$image" |
  strings | rg -C 10 'uploadrequest.cpp'
```

- The page's `importFiles` callback checks lowercased filename endings
  (`pdf`, `rmdoc`, `epub`, without requiring a dot). A single `.fb2`
  rejects the entire selection before upload.
- For each accepted file, `Cx` calls `jd(currentFolder)` first: a listing
  of `/documents/` for root or `/documents/<ID>` otherwise. Then it posts
  multipart field `file` to `/upload` with same-origin credentials and a
  30-second timeout. It expects HTTP 201 and refreshes the folder after
  the batch. There is **no explicit parent field** in the upload. A listing
  may set server-side folder state; its scope and behavior under concurrent
  navigation, prefetches or multiple tabs are unknown.
- Xochitl contains the upload route, filename and suffix processing strings,
  empty-file and disk-full errors and a success status string. These are
  consistent with a native handler, not proof of its exact allowlist,
  MIME checks, folder semantics or a returned UUID. The client expects PDF,
  EPUB and RMDOC support. No evidence establishes native FB2 support.

**Proposal, not implemented:** use a temporary, version- and digest-checked
overlay of the stock page. Split only exact `.fb2` suffixes (case-insensitive)
out of the selection; keep the existing importer and errors for the rest.
Capture the current folder ID at drop time. An approved same-origin bridge
would publish a closed file by atomic rename into the private inbox and
associate that ID with the job. A page-only change cannot write the inbox.
Do not add a second website. Prefer the stock EPUB upload over Librarian
only if the destination and resulting UUID can be reconciled reliably.
Use **one** registrar per job. An ambiguous timeout requires reconciliation,
not a second upload or automatic fallback.

**Stop for approval.** Before any tablet, upload or sync changes, agree on
a backed-up, unpaired test device and rollback. Check the exact build and
asset digest, then test stock uploads at root and in nested folders, inspect
the response and compare new IDs. Check two tabs, navigation mid-upload,
mixed selections, cancellation, retry after disconnect, duplicate drops
and annotated books. Only after separate approval test a temporary bridge
with size limits and no exposure beyond the stock USB session. Remove the
overlay and bridge, restore the original USB setting, verify the stock
asset digest and repeat the supported-format checks. Leave sync unchanged.

## Disposable KOReader experiment

**Simulator only.** My files opens the original FB2 in KOReader with one tap.
Xochitl still thinks the book is a notebook. Don't use this for a synced
library or as an installer on a tablet.

Requires a prepared emulator with the selected 3.27.1.0 firmware base,
`gh`, `tar` and `unzip`. Use `paperpro`, `remarkable2` or `remarkable1`.
From the repository root, download the pinned releases into the ignored
`target/` directory. `scripts/sim-fb2.py` checks their SHA-256 before unpacking.

```sh
gh release download v19-23052026 -R asivery/rm-xovi-extensions -p 'xovi-*.tar.gz' -D target --skip-existing
gh release download v0.5.3 -R asivery/rm-appload -p 'appload-*.zip' -D target --skip-existing
gh release download v2026.07.1 -R koreader/koreader -p 'koreader-remarkable-*.zip' -D target --skip-existing
python3 scripts/sim-fb2.py paperpro
```

The test starts from the firmware base with a fresh home partition, not the
saved library. It stages only the three samples plus a second FB2, *Mountain
Test*. The two FB2 UUIDs go into [the QML patch](../scripts/fb2-open.qmd).
Nothing is installed by the normal simulator commands.

1. The launcher starts `fb2-guest.sh` automatically and keeps the guest awake
   while it builds the Qt resource table. Wait for `Stock web interface ready`.
   In the [guest console](#controls-and-console), check
   `journalctl -b -u xochitl --no-pager | grep ExplorerView.qml`
   for the patch before tapping a book. Opening too early can change its type.
2. Tap `SampleFB2.fb2`, advance to *The blue envelope*, then use KOReader's
   top menu → hamburger → Exit → Exit. Tap `Second.fb2`, exit, then reopen
   the first book. Expect *Mountain Test* followed by *The blue envelope*.
   No file picker, EPUB or PDF is involved. Check the exact paths with
   `grep 'opening file' ~/xovi/exthome/appload/koreader/crash.log`.
3. Switch to list view from the sort menu. Repeat with the other FB2, then
   verify that the PDF and EPUB still open in Xochitl. Long-press an FB2,
   rename it without its extension, then move it into a new folder. Compare
   `.content`, `.metadata` and the two FB2 checksums before and after each step.
4. **Rollback:** close QEMU to discard the whole guest. To compare stock
   behavior within the same guest, exit KOReader and run
   `bash /home/root/fb2-guest.sh stock`. This removes the `/run` override and
   restarts Xochitl. It won't undo metadata changes. Repeated restarts during
   patch development hit the firmware start limit and rebooted the two ARM32
   guests. Both returned to the stock UI; on reMarkable 2 we verified no XOVI
   mappings and reproduced the stock renderer failure after rollback.

### What worked on 3.27.1.0

The grid and list both call `ExplorerView.openId`. The patch delegates every
UUID except the two staged books to the original function. For a match, it
passes the absolute `<uuid>.fb2` path as a single AppLoad argument. The title
and folder are never used to pick a file.

- **Paper Pro:** [one grid tap](spike-artifacts/native-fb2/paperpro.png)
  opened *The Tide Post*. The independent AppLoad test opened the first book,
  then the second, then [resumed the first on page 2 of 7](spike-artifacts/native-fb2/resume.png).
  Normal exit returned to My files. Renaming `Second.fb2` to `Snow` still
  opened *Mountain Test*.
- **reMarkable 2:** the grid opened *The Tide Post* and the
  [list opened Mountain Test](spike-artifacts/native-fb2/list-book.png).
  Normal exit returned to the list. Both controls used the stock reader.
  Four document entries remained, with both FB2 types and hashes intact.
- **reMarkable 1:** the second book opened from the grid and again after
  [renaming and moving it](spike-artifacts/native-fb2/moved.png). Its UUID
  and bytes stayed the same. The only new entry was the destination folder.
- **Paper Pro Move:** not tested; the emulator cannot boot it. No hardware,
  USB import, cloud sync or other firmware versions were tested.

### Remaining limits

- Opening via the patch did not rewrite either FB2. **Renaming alone** on
  Paper Pro changed `fileType` to `notebook` before any move. The same type
  was observed after rename and move on reMarkable 1. The UUID still worked,
  but covers and progress in My files are not reliable. Search, recents and
  other paths that bypass `ExplorerView.openId` are outside this test.
- KOReader's `docsettings/home/root/.local/share/remarkable/xochitl/<uuid>.sdr/metadata.fb2.lua`
  under `~/xovi/exthome/appload/koreader/` holds its reading state. We verified
  the saved position, not annotation round-tripping. KOReader annotations do
  not become native reMarkable notes.
- On reMarkable 2, temporarily removing either the second fixture or
  `koreader.sh` left the list unchanged and logged `FB2 unavailable`.
  Removing execute permission instead produced an empty AppLoad window
  and `execve: Permission denied`; the FB2 type stayed intact. A launch
  request is not proof that KOReader started. The prototype checks small
  fixtures synchronously in QML and should not be used for large books.

## Controls and console

Click to tap. Press `T` for touch input or `P` for pen input. Use QEMU’s
Power key to wake the tablet. The macOS window keeps the display aspect ratio.

Run the `nc -U …/console` command printed at startup in another terminal
for a guest root prompt. The web relay pauses while the console owns the
serial port. Type `exit` to resume web access. The library lives
at `/home/root/.local/share/remarkable/xochitl/`. Back it up before changing it:

```sh
tar -C /home/root/.local/share/remarkable -czf /tmp/xochitl-backup.tgz xochitl
```

That archive is temporary and stays inside the guest. For a persistent backup,
run `poweroff` in the guest before copying its machine directory on the host.
