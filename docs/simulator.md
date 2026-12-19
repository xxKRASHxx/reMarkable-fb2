# Simulator

[eink-emulator](https://github.com/katadelos/eink-emulator) boots reMarkable
firmware in QEMU. The default instance is Paper Pro (`ferrari`) on 3.27.1.0.
Interactive launches include the [stock web interface](#stock-web-interface-over-serial)
over QEMU's serial port. Wait for `Stock web interface ready` and open the
printed URL (normally <http://127.0.0.1:8088/>). There is no Wi-Fi, physical
USB networking, cloud sync or firmware update service.

## Setup

For the native FB2 demo, start with [Reproduce](#reproduce). To prepare
the emulator alone on macOS, run `brew bundle` from the repository root,
then start a disposable Paper Pro:

```sh
scripts/simulator.sh files
```

The first run downloads firmware, builds QEMU and prepares the firmware
base. `files` starts from that base with a fresh home directory, leaving
your saved library alone. `scripts/simulator.sh run` uses a saved disk under
`/var/tmp/remarkable-fb2/eink-emulator/machines/`.
Use `scripts/simulator.sh list` to see saved instances. Pass `rm1` or `rm2`
after `run` to select another model. Paper Pro Move does not boot here.

For the [signed Vellum lifecycle test](vellum.md#reproduce), run
`make package-test` from a trusted checkout. It calls
`scripts/simulator.sh prepare` to build QEMU and the Paper Pro firmware
base without creating or updating a saved machine. The test boots a
headless guest with a fresh home, the bundled FB2 fixture and signed
packages. It doesn't scan your `device-files/` directory or expose a
localhost server. The disposable disk is discarded on exit.

### Reproduce a failed integration check

Use a clean, trusted checkout of the failing commit. Install the [host
tools](releasing.md#before-the-first-merge) and check free space for Docker
images, QEMU, firmware and temporary disks. In one shell, from the repo root:

```sh
REMARKABLE_FB2_STATE=$(mktemp -d /var/tmp/fb2.XXXXXX) || exit 1
export REMARKABLE_FB2_STATE
make package-artifacts
make web-test-existing
make package-test-existing
```

If you already have the matching artifacts staged, rerun just the failing
test. Both `-existing` targets require files from the same build and must
fail if any are missing or mismatched. Don't fill gaps with `make dist`:
it builds a separate pair of binaries. To test a new local candidate, run
`make package-artifacts` again and repeat the checks. Compare your
[build record](redistribution.md#build-and-verify-the-release-candidate)
with the one from CI. Different signing keys change the APK hashes.

If preparation fails, start with the first missing host tool. Check that
you can download from GitHub and verify the firmware digest against
[the launcher](../scripts/simulator.sh). Don't bypass the digest check.
Use a fresh state directory to rule out a partial download. Neither test
needs a saved machine.

If the guest stalls, look in the serial log for the last successful boot
or registration step. Exit any interactive serial shell before testing
HTTP. After shutdown, discard only the scratch state you created and
`unset REMARKABLE_FB2_STATE`.

## My files

Put books in [device-files/](../device-files/), using subdirectories for
folders. Hidden entries and symlinks are skipped. The bundled samples share
the text and illustrations of *The Tide Post*. The PDF has five pages;
the EPUB reflows according to reader settings.

- **Temporary:** `scripts/simulator.sh files` or **Debug: Paper Pro (temporary)**
  starts a disposable guest with the host samples. Closing it discards notes.
- **Saved:** `scripts/simulator.sh setup` stages files on a stopped disk.
  `scripts/simulator.sh run` runs setup and boots it. The editor's model-specific
  Build and Debug actions use the same commands. `make sim-install`
  builds and stages both binaries and the simulator adapter on an existing
  stopped Paper Pro. It checks for the saved disk before building or
  downloading assets. Never use this target in CI or for disposable checks.

With [both binaries and the pinned assets](#reproduce), Paper Pro stages
each local book as an [inbox submission](#inbox-and-job-state) and publishes
it at boot. Without the prerequisites, a fresh instance reports stock
PDF/EPUB-only mode. Restore missing assets to refresh a previously enabled
instance. reMarkable 1 and 2 use the stock path. Only the explicit
[KOReader experiment](#disposable-koreader-experiment) seeds raw FB2 entries.

**Before using a saved instance**, shut it down and copy its machine
directory. The updater also keeps `disk.before-device-files.qcow2` beside
`disk.qcow2` on the first replacement. This isn't a rolling backup.
The native launcher tracks seeded source hashes separately in
`/home/.fb2-seeds.json`, so a refresh doesn't re-add a deleted sample.
Changing the bytes creates a new input. Removing a host file is not a
request to delete a native book.

### Upgrading the legacy demo

The first native refresh stages `SampleFB2.fb2`. Let the guest import it
at boot, then shut the guest down. The **next refresh while the guest is
stopped** can move the untouched old Notebook to Trash. Before changing
the scratch image, the [staging code](../scripts/sim/files.py) creates a
fresh `disk.before-fb2-retirement-<timestamp>.qcow2` backup beside the
stopped disk. If the backup fails, the saved disk stays unchanged.

Only the bundled root sample qualifies. The updater checks its old
`/home/.device-files.json` path, deterministic UUID, original SHA-256,
seed history, untouched metadata and `fb2` content, and absence of sidecars
or ink. It also requires a unique, completed `demo` receipt, identical
private FB2 bytes, the exact EPUB link, and an active root EPUB with a
readable ZIP, valid checksums and the five chapters of *The Tide Post*.
An opened Notebook rewritten as `notebook`, a moved or annotated entry,
or an uncertain replacement stays in place with its manifest record.
Retirement changes only the old document's parent and drops its manifest
record. It never deletes the old payload or resets the seed history.

`make test-host` runs the installed registrar against a fake broker.
The retirement tests simulate registration at boot on scratch ext4 images
without opening a saved disk. You'll need e2fsprogs and jq on the host.
Once the PR is ready, the staging checks use the built binaries and
pinned assets.

## Stock reader check (Paper Pro, 3.27.1.0)

This earlier check used a stock guest seeded with **raw** FB2 files, before
the launcher switched to the inbox. The [EPUB](spike-artifacts/native-fb2/stock-epub.png) and
[PDF](spike-artifacts/native-fb2/stock-pdf.png) both displayed the story and
lighthouse. `SampleFB2.fb2` opened a [blank writing surface](spike-artifacts/native-fb2/stock-fb2.png).
On loading the library,
Xochitl logged `Read fileType is undefined, falling back to Notebook` for
`d44339ba-ac59-53d8-b46a-9a6752dd3a21`. Tapping it logged `Factory: unknown
key ''` and `no renderer possible for file type:`. After closing, `.content`
said `notebook` instead of `fb2`. No native FB2 handler was identified.

We ran these commands in the guest before opening the book and after closing it:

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

In the earlier Paper Pro 3.27.1.0 demo the stock reader opened an EPUB converted from
`SampleFB2.fb2`. It retained pen marks and reading position after a repeat
drop. Use the native table of contents to change chapters: the inline
chapter links didn't work in this test. The [headless web check](#headless-web-check)
verified the updated daemon and relay on a disposable disk. The offline
installer and [legacy migration](#upgrading-the-legacy-demo) were tested
separately on throwaway images, not a user's saved disk.

### Reproduce

Set up the [development environment](../README.md#development) and install
`gh` and `tar`. From the repository root, prepare the firmware base without
refreshing a saved disk:

```sh
scripts/simulator.sh prepare
make dist
scripts/simulator.sh native-assets
scripts/simulator.sh native
```

Repeat `make dist` after changing Rust. It runs `make device` and copies
the ARM64 musl releases to `dist/fb2d` and `dist/fb2-convert`.
`native-assets` downloads XOVI v19-23052026, Librarian v0.4.0 and ARM64
jq 1.8.1 into `target/` and checks their SHA-256 hashes.
To test the signed local APK with dependencies from the stable index, see the
[disposable Vellum check](vellum.md#reproduce).

The [launcher](../scripts/sim/__main__.py) reads `dist/` without rebuilding,
checks the assets and builds a temporary disk from the firmware base.
It taps empty space during startup to avoid an idle freeze.
Wait for `Native import ready` before using the display. The directory
printed at startup contains `console.log`, a serial
socket (`nc -U "$work/console"` with `work` set to that directory) and
`qmp.sock`. Type `exit` to give the serial port back to the web interface.
`--headless` uses these same sockets without a window.

The [guest script](../scripts/sim/guest/native-guest.sh) restarts Xochitl **once**
with a `/run` override for XOVI, its message broker and
[Librarian 0.4.0](https://github.com/rmitchellscott/rm-librarian/blob/v0.4.0/src/main.cpp).
No AppLoad, QML patch or KOReader is active. The guest publishes both the
reference EPUB and the sample FB2 to the private inbox. A runtime systemd
service runs `fb2d`. The demo checks for two distinct receipts, matching
source bytes and a working private EPUB link before reporting readiness.
Look for two EPUBs: **SampleEPUB** and **The Tide Post**. That second
title is specific to the sample. Other imports use the filename without
its extension if the broker can handle it, or a hash-based title otherwise.

- `scripts/simulator.sh native --reference-only` exercises the registrar
  twice on the same reference EPUB, without Rust binaries or web FB2 intake.
- `scripts/simulator.sh native --offline dist/sample.epub` stages the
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
`fb2d` with the [Librarian registrar](../scripts/native-register.sh) and
[folder resolver](../scripts/native-folder.jq) installed under
`/home/root/.vellum/share/remarkable-fb2/`. It uses `/home/root/.vellum/bin/jq`.
The [simulator wrapper](../scripts/sim/guest/sim-register.sh) supplies the demo assets
and checks the simulator markers. A standalone `fb2d` without `--registrar`
only converts, validates and queues. Neither service listens on the network.
One daemon owns a private root at a time. With `--once`, it processes
available work in a single scan. In normal service mode it waits for
renames into `inbox/`.

The default root is `/home/root/.local/share/remarkable-fb2` (mode `0700`).
Use `--root PATH` for isolated tests. The native library defaults to
`../remarkable/xochitl` relative to that root; `--library PATH` overrides
it for a mock library. `fb2-convert` must be next to `fb2d` unless you
specify `--converter PATH`.

The [queue](../src/fb2d/queue.rs) accepts work from the web relay, the
[drive adapter](../src/fb2d/drive.rs) and local producers.
Each producer creates `staging/<id>/` with two closed regular files:
`payload` and `metadata.json`. Use a unique ID of up to 128 ASCII letters,
digits, hyphens or underscores. For example:

```json
{"originalName":"Title.fb2","source":"local","destination":"Books/Fiction"}
```

`source` is `web`, `demo`, `local` or `usb-drive`. Use `""` for root, a
lowercase folder UUID or a relative path for `destination`. Do not use an
absolute path, empty path components, `.` or `..`. The adapter can request
missing folders by path. Don't fall back to root if a name is ambiguous,
a UUID is missing, a folder is in Trash or a parent changed. The registrar
rejects paths over 512 characters and broker delimiters such as
commas, colons, backslashes and angle brackets.

Sync both files and their directory, rename the whole directory to
`inbox/<id>/` on the same filesystem, then sync both parent directories.
Do not write directly to a final name: the startup scan assumes it is
complete. Legacy closed `.fb2` file drops and a pre-upgrade `pending.fb2`
are still accepted. Incomplete submissions, linked payloads, unsupported
formats, empty files and inputs over 64 MiB go to `rejected/`.

`jobs/<source-sha256>/` contains active or unresolved work. The daemon
deduplicates by **source bytes**, across filenames and sources. It converts
only FB2 with [fb2-convert](../src/fb2-convert/main.rs)
(`original.fb2` → validated `book.epub`). EPUB, PDF and RMDOC pass
through unchanged. The registrar **refuses RMDOC** before requesting an
import: Librarian 0.4.0 uses `unzip -o` with the archive's embedded UUID, which
can overwrite existing books and notes. The job stays private. RMDOC web
uploads still use the stock handler. Worker output is limited to 128 MiB per file; the default
`--timeout-secs` is 120 per worker.

### Private library and recovery

After a verified import, Xochitl owns the document, annotations and reading
position. The only permanent private receipt is `library/<uuid>.metadata`.
It contains `originalName`, `originalFormat`, `targetFormat`, `source`,
`sha256` and UTC `importedAt`. The filename supplies the Xochitl UUID.
FB2 imports also keep the exact original as `<uuid>.fb2` and a symlink
`<uuid>.epub` to `../../remarkable/xochitl/<uuid>.epub`. Native pass-through
books need only the receipt. Never write through the link.

**Back up private originals before purge.** `vellum del remarkable-fb2`
keeps the private directory. [Explicit purge](vellum.md#removal-and-purge)
removes all of it, including originals, queued submissions and receipts,
without deleting native books or annotations. Reinstalling after purge
cannot recover the receipts used to recognize duplicates.

The installed unit uses `--wait-for-registrar`. Before recording intent,
`fb2d` runs the registrar's read-only `--ready` probe. It checks the broker
FIFOs, the current Xochitl invocation's `Library resolved` journal entry
and a fresh UUID echo from Librarian's `lookupEntry`. If the probe exits
with status 75, the book stays queued. The daemon checks again in five
seconds without counting this as a job attempt. It skips the probe when
the outcome of an import is uncertain.
The daemon stays running when Xochitl restarts. Only use this option with
registrars that implement the probe.

The daemon records `registering` before calling the registrar with the
absolute book path, lowercase source SHA-256, destination, original filename
and lowercase target format without a dot. It expects one lowercase UUID
on stdout and exit status zero. It then checks the unique native payload,
document type and parent. It syncs the original and link before publishing
the receipt by atomic rename. Only then can it remove the job.

- On startup, the daemon rebuilds the hash index from receipts. If the
  registrar's successful reply is in `registered`, the daemon can recheck
  the native document and finish an interrupted archive without calling the
  registrar again. A committed receipt permits cleanup of the matching job.
  Conflicts require inspection.
- Existing `jobs/<hash>/imported.uuid` jobs migrate only if the original
  hashes correctly and the retained EPUB matches one native document of
  the right type and UUID. Unknown historical provenance stays `null`.
  Unverifiable jobs keep their files and never trigger another registration.
- Check `error.txt` for the attempt count and last failure. Conversion
  errors get up to three attempts. During registration, exit 75 confirms
  **no import** and permits a bounded retry. The adapter keeps `.librarian/`
  with the job before requesting a folder or document. A timeout, lost
  reply or malformed UUID after a write request is ambiguous.
  If `registering` remains without `registered` or a verified legacy UUID,
  stop the daemon and compare `registrar.stdout`, the retained payload,
  native metadata and parent. Never clear intent, rerun the registrar or
  fall back to another uploader based on a filename alone.
  If an operator independently verifies a single matching UUID, that UUID
  can be recorded in the stopped job's `imported.uuid` for the migration
  check on restart. Keep the intent and retained book intact. Do not add a
  second response if `registered` already exists.

Rename, move, Trash and restore leave the original attached to its UUID.
A repeat drop reports the existing location in the daemon log when available.
On a disposable Paper Pro 3.27.1.0, moving a nested EPUB to Trash changed
its parent to `trash`. Restore kept the UUID and returned it to root.
After permanent deletion, Xochitl removed the document files and left
`<uuid>.tombstone` containing a 24-byte timestamp. That's an observation
from this build, not a guarantee or an automatic cleanup trigger.

Neither the marker alone, a broken link nor a missing listing proves
permanent deletion. **Only after independently confirming permanent
deletion**, stop the daemon, back up the private library and run
`fb2d --root "$root" --confirm-deleted "$uuid" "$hash"` against the same
native library. Supply the full source SHA-256 from the receipt and the
same `--library` override if used.

The command accepts an otherwise absent native UUID with or without a
single regular `<uuid>.tombstone` (1 byte to 32 KiB). It leaves the marker
untouched. A symlink, hard-linked marker, other native remnant for the UUID,
unresolved job or mismatched receipt blocks cleanup. Do not remove native
files to force this check. Successful cleanup removes only the private
original, link itself, receipt and associated registration state. A later
deliberate submission can import those bytes again. Cleanup does not reset
the simulator's seed history or delete host or drive files.

### Read-only drive import

`fb2d --root PATH --import-drive MOUNT` reads only `MOUNT/Import/` on an
**already mounted** drive and exits after a single pass. Subdirectories
become relative destinations. Use a private root outside the mount. No
browser, USB web session or network service is required. Run again after
reconnecting. An interrupted copy cannot publish a partial submission.

To try it from the repository root with a fake mount in the Linux
development environment, run:

```sh
make build
scripts/dev.sh sh -eu -c '
  work=$(mktemp -d)
  mkdir -p "$work/drive/Import/Books/Fiction"
  cp device-files/SampleFB2.fb2 "$work/drive/Import/Books/Fiction/"
  for scan in 1 2; do
    cargo run --locked -p fb2d -- --root "$work/private" --import-drive "$work/drive"
  done
  sha256sum "$work/drive/Import/Books/Fiction/SampleFB2.fb2" "$work/private/jobs/"*/original.fb2
  printf "Queued EPUB: %s\n" "$work/private/jobs/"*/book.epub
'
```

This queues one EPUB without a registrar. Publishing requires a compatible
`--registrar` and native library. The simulator adapter is guest-only;
do not run a second daemon against the same root.

We also booted a disposable Paper Pro with the stopped-disk installer
applied to a scratch image, without starting the web relay or configuring
USB networking. Both USB interfaces reported `NO-CARRIER`. The demo
imported one PDF, one EPUB and one converted FB2. After stopping
`native-fb2d`, two `--import-drive` scans with the guest registrar created
`Offline/Fiction/Test` once and recognized a renamed copy of the root demo
without moving it. Both source hashes matched the private originals and
`jobs/` was empty. This tested a directory, not physical USB host mode,
power delivery or automounting.

### Reading and recovery checks

These reader observations are from the earlier disposable demo. To repeat
the checks with the current archive, open **The Tide Post**:

1. Dismiss the tips. Page overview showed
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
3. Repeat the drop using the guest commands below, wait for `duplicate`
   in the journal, then
   [reopen the book](spike-artifacts/native-reopen.png). It resumed on page
   4 (`lastOpenedPage: 3`), with both strokes. The UUID, EPUB, original FB2
   and ink file hashes stayed unchanged. This tests notes **after** reflow,
   not alignment across subsequent layout changes.

Inside the disposable demo guest after `Native import ready`, find the
sample by its receipt, compare the hashes and publish a duplicate:

```sh
root=$HOME/.local/share/remarkable-fb2
lib=$HOME/.local/share/remarkable/xochitl
hash=$(cat "$HOME/native/demo.fb2.sha256")
(
  set -eu
  receipt=$("$HOME/native/jq" -nr --arg hash "$hash" '
    [inputs | select(.sha256 == $hash) | input_filename] |
    if length == 1 then .[0] else error("expected one receipt") end
  ' "$root"/library/*.metadata)
  uuid=${receipt##*/}
  uuid=${uuid%.metadata}
  test "$root/library/$uuid.epub" -ef "$lib/$uuid.epub"
  sha256sum "$root/library/$uuid.fb2" "$lib/$uuid.epub"
  for ink in "$lib/$uuid"/*.rm; do
    if test -f "$ink"; then sha256sum "$ink"; fi
  done
  stage=$(mktemp -d "$root/staging/repeat-XXXXXX")
  cp "$root/library/$uuid.fb2" "$stage/payload"
  printf '%s\n' '{"originalName":"Repeat.fb2","source":"local","destination":""}' > "$stage/metadata.json"
  sync
  mv "$stage" "$root/inbox/${stage##*/}"
  sync
)
journalctl -b -u native-fb2d -o short-precise --no-pager
```

Before the archive was in place, we tested these failures in disposable guests:

- A truncated `<FictionBook>` failed three attempts and retained the source
  and `error.txt` without an EPUB. The daemon continued accepting drops.
- A test converter wrote eight partial bytes and paused. Killing that
  transient service and starting the normal one discarded scratch output
  and imported the second book once without restarting Xochitl.
- A test registrar paused after Librarian returned a UUID. Killing its
  service before the legacy `imported.uuid` was committed left `registering`
  intact. Restart and re-drop did **not** import again. Manual reconciliation
  matched `registrar.stdout` to the native EPUB and recovered the same UUID
  without an additional broker import. Use the [current recovery rules](#private-library-and-recovery)
  for new jobs.

The [adapter](../scripts/native-register.sh) assumes one writer and a small
library. It looks for a unique byte match to the **retained** EPUB or PDF,
checks its companion files and uses a request marker for each source.
A fresh conversion can produce different bytes.
Only Librarian's `importDocument` performs live registration. That extension
itself creates files and queues library notifications; it isn't an official
transactional importer. A UUID alone doesn't prove the UI loaded the book.

### Emulator measurements

These measurements come from two earlier ARM64 release runs in QEMU,
not hardware benchmarks. A separate warm conversion of the 45,907-byte
sample took 0.08 s with 7,168–7,200 KiB peak RSS. The equivalent command today is
`busybox time -v ~/native/fb2-convert "$root/library/$uuid.fb2" /tmp/bench.epub`
with a fresh output path. The daemon's `/proc/$(pidof fb2d)/status` showed a 736 KiB
`VmHWM` excluding workers. The registered EPUBs were 33,581 and 33,583 bytes.
Guest journal time from `watching` to `imported` was 1.09 and 0.78 s,
including queueing and registration. When we first opened the book, about
1.32 s elapsed between `EntityOpen::open` and the first logged page load.
The reader created a 352,136-byte pagination cache. The log gives us an
estimate for the first page, not a measurement of full display refresh
or total UI memory.

## Stock web interface over serial

**Debug** and `scripts/simulator.sh run` start a saved guest. The
`web --saved paperpro` option also opens the saved disk. Web uploads
persist there. The temporary **Debug** action, `scripts/simulator.sh files`
and the `native`, `koreader` and default `web` modes use disposable disks. Closing
QEMU stops that guest's server. Build, setup and list don't start a guest.

The server binds only to `127.0.0.1`. Concurrent sessions use the next free
port starting at 8088. To require a specific port, set
`REMARKABLE_FB2_WEB_PORT=9000` before launch or use `scripts/simulator.sh web --port 9000`.
An explicitly selected port must be free. The launcher prints the URL
without opening a browser. `Stock web interface ready` alone means only
that the relay is available.

### Import or drop an FB2

Use the [native demo](#reproduce) and look for `FB2 enabled for Import and drop.`
If that message is missing, don't assume the page will accept FB2. The
guest checks firmware 3.27.1.0 and inbox readiness. The relay checks the
stock JavaScript digest and hook before serving a temporary
[page change](../scripts/sim/web-import.js). It does not replace the firmware
asset, install a second site or expose another HTTP route.

Open the printed URL. Choose **My files** or a folder and use **Import**
or drop files. For a new import use a plain FB2 with different bytes from
the bundled sample; renaming the sample just tests deduplication.
The page captures the folder at selection or drop. Only names ending
in `.fb2` (case-insensitive) take the inbox path through the existing
same-origin `POST /upload`. Conversion runs in the guest. Supported EPUB,
PDF and RMDOC web uploads stay on the stock path, including in mixed
selections. They don't get private receipts from `fb2d`.

- **Verified at …** (HTTP 201) shows the current path and UUID, including
  for a duplicate. The guest checked the unique receipt, archived FB2 hash,
  EPUB link, unique native payload, document type and folder chain. This
  doesn't test opening the book in the reader.
- **Already in Trash** (409) means the book or an ancestor is in Trash.
  Restore it on the tablet. A duplicate upload won't move it.
- **Queued** (202) means the guest accepted the submission. Refresh later.
- **Unconfirmed** or a lost response needs [reconciliation](#private-library-and-recovery).
  Do not send the file to a second importer. An import error may leave
  `jobs/<sha256>/error.txt` for diagnosis.

### Headless web check

Run the [native demo](#reproduce) with `scripts/simulator.sh native --headless`.
After `FB2 enabled for Import and drop.`, use the printed `nc -U` command.
Create the test folders in this **disposable guest** and copy the returned
`Harbour` UUID. Exit the console to resume HTTP.

```sh
systemd-run --pipe --quiet --wait -p RuntimeMaxSec=15 bash -ec \
  'echo ">eensureFolder:WebChecks/Harbour" > /run/xovi-mb; cat /run/xovi-mb-out'
exit
```

On the host, set `base` to the printed origin (no trailing slash), `folder`
to that UUID and `book` to a valid FB2 with new content. List root immediately
before uploading to test that the explicit FB2 destination wins.

```sh
curl -sS "$base/documents/"
curl -i -H "Origin: $base" -H "X-FB2-Destination: $folder" \
  -F "file=@$book;filename=Winter Signal.Fb2;type=application/x-fictionbook+xml" "$base/upload"
curl -sS "$base/documents/$folder"
curl -i -H "Origin: $base" -H "X-FB2-Destination: $folder" \
  -F 'file=@device-files/SampleFB2.fb2;type=application/octet-stream' "$base/upload"
curl -sS "$base/documents/"
curl -sS "$base/documents/$folder"
curl -i -H "Origin: $base" -F file=@device-files/SampleEPUB.epub "$base/upload"
curl -sS "$base/documents/$folder"
```

On Paper Pro 3.27.1.0 both FB2 requests returned 201. **Winter Signal**
was the only EPUB in `WebChecks/Harbour`; its listing matched the returned
UUID and `Parent` was the `Harbour` UUID. The duplicate returned
`My files/The Tide Post` with the original demo UUID and didn't change either listing.
The stock EPUB request returned 201 without a UUID and added a second,
distinct EPUB in `Harbour`. Compare IDs, not titles.

### Concurrent FB2 uploads and a lost reply

After [setup](#reproduce), run `python3 -B -m scripts.sim.smoke_web`. The
[smoke test](../scripts/sim/smoke_web.py) starts its own disposable headless
Paper Pro, creates the folders above, and shuts the guest down via QMP.
Add `--epub "/path/to/book.epub"` to test a multi-megabyte stock upload
first. The test checks for HTTP 201, exactly one new EPUB in the root
listing, and a working relay for the subsequent FB2 requests.

On 3.27.1.0 two HTTP clients paused halfway through separate `POST /upload`
bodies while other requests listed `Harbour` and root. Both uploads then
finished. **East Signal** appeared once in `WebChecks` and **West Signal**
once in `WebChecks/Harbour`, with distinct EPUB UUIDs and the requested
parents. The second client closed without reading its response. We found
**West Signal** in the listing before retrying the same bytes. The retry
returned its existing UUID and path; all three listings stayed unchanged.

These requests overlapped on localhost. The relay still serializes guest
transfers. The lost reply was between client and relay, not between `fb2d`
and the registrar. `make test-host` runs the Python web tests. Test the
page callback separately with `make test-node`. This relay check didn't
exercise browser tabs, picker or drop events, or concurrent stock uploads.
The [Chrome fixture](#connected-chrome-and-arm64-fixture) uses a different
callback and no guest.

### Stock upload comparison

For a standalone test with a prepared Paper Pro firmware base, run
`scripts/simulator.sh web` and open the printed URL. In **Books**,
click **Import** and choose `device-files/SampleEPUB.epub`. Check for
**The Tide Post** in that folder on the simulator. Closing QEMU stops the
relay and discards this guest, its uploads and its notes.

The [guest script](../scripts/sim/guest/web-guest.sh) gives the isolated loopback
interface the name `usb0` and address `10.11.99.1` before restarting Xochitl.
On saved simulator disks the launcher stages `/home/.sim-web.sh` and enables
`WebInterfaceEnabled` in the guest settings. The link itself is temporary.
The [host relay](../scripts/sim/web.py) forwards web assets, listings, uploads
and downloads over the serial console. Xochitl handles stock uploads without
XOVI, Librarian, an FB2 converter or a physical USB connection. Use small
books: requests are serialized, the relay caps complete multipart
bodies at 15 MiB, and the page times out after 30 seconds. Check the library
before retrying a timed-out upload.

On 3.27.1.0, listing **Books** and then sending an EPUB with no parent field
returned HTTP 201 and `{"status":"Upload successful"}`. The subsequent
listing showed a new EPUB with the **Books** parent ID. The response body
didn't include its UUID. In another disposable run we listed **Books/Fiction**
and then root before posting: the book landed at root. A separate upload
to **Books/Fiction** committed despite a client timeout. These were
interleaved HTTP requests, not tests of simultaneous stock browser tabs.

### Stock upload control without Librarian

With the [host tools](#setup) and [Docker environment](../README.md#development)
ready, run `make stock-upload-test` from the repository root. It builds only
the ARM64 `fb2-convert`, prepares the pinned firmware base and boots a
headless Paper Pro with an empty **Books/Fiction** folder. It doesn't
require `dist/`, a package, a saved machine or native extensions.

The [host](../scripts/sim/smoke_web.py) sends the bundled `SampleFB2.fb2`
over the simulator console into guest RAM. The
[guest](../scripts/sim/guest/stock-upload.sh) makes both requests directly
to Xochitl at `10.11.99.1`. No host relay, browser, XOVI or Librarian runs.
On 3.27.1.0 the check passed:

1. `POST /upload` with the original FB2 returned HTTP 400,
   `Unsupported file type: fb2`. The folder stayed empty and the native
   library gained no document.
2. The guest converted those bytes, removed the temporary FB2, listed
   **Books/Fiction** again and posted the genuine EPUB. HTTP 201 created
   exactly one new document. Its UUID, parent and EPUB type agreed across
   the listing and native files. The stored EPUB matched the converter
   output byte for byte.

The check prints the UUID and SHA-256 for that run, cleans up the temporary
files and discards the guest. Neither value is fixed across runs. This
proves the EPUB handoff only. The converter received its input from the
console, not from the rejected request. The test doesn't cover USB FB2
intake, concurrent navigation, opening the book or physical hardware.

#### Stock destination check

`make stock-destination-test` **failed on Paper Pro 3.27.1.0** on
19 December 2026. Two fresh guests produced the same result: all eight
EPUBs returned HTTP 201 and four landed in the wrong folder. Every
placement matched the last completed folder listing, even when it came
from another connection.

The same control boots a fresh disposable guest and converts eight title
variants of the pinned sample in RAM. Each client sends `GET /documents/`
or `GET /documents/<Fiction UUID>` and reuses that TCP connection for
`POST /upload`. These are direct multipart requests to stock Xochitl,
not two real browser tabs. Only the tagged requests add the prototype's
`X-FB2-Destination` header (`root` or the selected folder UUID).

- With no intervening request, `Nested` went to **Books/Fiction** and
  tagged `Root` went to root.
- When another connection finished listing the opposite folder before
  the POST, tagged `NestedThenRoot` went to root and tagged
  `RootThenNested` went to **Books/Fiction**.
- For each overlapping pair, A sent half its multipart body. B then
  listed the opposite folder, uploaded and received 201 before A sent
  the rest. Untagged `StockA` (nested) and `StockB` (root) both went to
  root. Tagged `TaggedA` (root) and untagged `NativeB` (nested) both
  went to **Books/Fiction**.

The check compares the listings with native metadata, EPUB type and
stored SHA-256 for each distinct UUID. It prints the selected and actual
parents, UUIDs and hashes before failing on a wrong destination. In the
second run, `TaggedA` had UUID `cdcbe505-b6fc-4ae1-b590-ee679f3d32da`
and SHA-256 `880bd08498f121e270dba80a13b0de1ff006edf6b9d7322628db07ec1de7f5f7`.
Its parent was `7e6503ef-99be-5f8f-af5d-26aba041aff2`, not root.

Neither the header nor connection reuse bound the parent. These observations
don't establish when Xochitl chooses a folder internally. Until a controller
can import into the selected folder or refuse in one operation, reject FB2
before handoff, including at root. Don't retry or move a book after an
uncertain response.

#### Serialized stock uploads

`make stock-serialized-test` passed twice on fresh Paper Pro 3.27.1.0
guests on 19 December 2026. **Only cooperating clients were protected.**
Run `make stock-destination-test` separately for the counterexample. It
still failed on four of eight placements.

Two guest processes each captured a different parent before starting
their ARM64 conversions concurrently. A third listed the opposite folder
before the first upload. Each producer then took the same test-only
directory lock, listed its captured folder again, required HTTP 200 and
a complete listing, and posted an untagged EPUB on that connection.
It held the lock through the entire upload and response. Conversion and
multipart preparation stayed outside the lock.

The first producer paused halfway through its POST until both the second
producer and a prefetch tried and failed to take the lock. The prefetch
also had to fail while the second POST was halfway through, then succeed
after its response. Both orders passed: **Books/Fiction** then root, and
root then **Books/Fiction**. All four POSTs returned 201.

Two client-side checks discarded replies after reading them from stock
Xochitl. Discarding the selection result stopped `NoSelection` before
POST. Discarding the upload response left `Lost` unconfirmed and blocked
`Queued` before selection. No retry ran. A separate inventory found
`Lost` once at root and no extra documents. The host matched all five
distinct EPUB hashes to UUIDs, listing parents, native metadata and file
types. This simulated lost results, not a network outage or a server 404.

The lock lives in guest RAM. Xochitl doesn't take it. An independent
stock client can still list another folder during an upload, as `StockA`
and `StockB` did in the [negative control](#stock-destination-check).
The test doesn't cover a folder being moved or trashed, or prove that
all paths can participate. Keep the [integration gate](#native-usb-integration-gate)
closed until the controller can enforce the selected parent or refuse.

### Unmodified QtWebApp build control

On 19 December 2026 the ARM64 Release build reproduced twice and matched
the observable ELF requirements of Paper Pro 3.27.1.0. **Replacement is
still unproven.** Only the stock library ran. The firmware doesn't identify
its exact QtWebApp source revision or expose all public type layouts.

With the [host tools](#setup), `gh`, `curl` and Docker with Linux ARM64
support, run `scripts/simulator.sh prepare` if the pinned firmware isn't
ready, then `make build-qtwebapp`. This was tested on Apple Silicon with
the project Colima profile. The
[host check](../scripts/sim/qtwebapp.py) verifies the prepared rootfs, fetches
the pinned inputs on first use, checks their SHA-256 even on cache hits and
keeps the controls in ignored `target/qtwebapp/run-*/{first,second}`. It
uses read-only `debugfs` and boots one disposable, network-isolated guest
to [check the stock mappings](../scripts/sim/guest/qtwebapp.sh). No candidate,
SDK, FB2, converter or extension enters the guest. No saved disk or package
is needed. `make test-host` covers the verifier without downloading inputs.

Inputs and provenance:

- [reMarkable/qtwebapp at b8e79f0](https://github.com/reMarkable/qtwebapp/commit/b8e79f0f7b4aefd64b0f6a4b28a659a26cc96713)
  declares 1.8.3. It was the last commit on `main` before the library's
  6 May 2026 filesystem timestamp. GitHub reported a valid signature; all 87 files
  in the API tarball matched tree `c1dbcece623df8ddfeeb80a66d74d16259390ac3`.
  Tarball SHA-256: `e3a651fc262a39f3f6ff0dd1035cf486719dbcab78857ac94cdfd51944e9e11e`.
  Its LGPLv3 `LICENSE` matches `/usr/share/common-licenses/qtwebapp/copyright`.
  The repository has no 1.8.3 tag and the firmware license manifest
  doesn't identify the commit.
- The [vendor SDK index](https://developer.remarkable.com/links#remarkable-software-development-kits)
  lists Ferrari 3.27.0.97 (Codex 5.7.119) for Linux aarch64 hosts,
  not 3.27.1.0 (5.7.121). The 467,662,749-byte installer matched the
  published object MD5 `52a1c907491fde37ded61b58518ee507`; the local
  SHA-256 pin is `218847107b9fca7bff8fb92db01ef5f74ec3df283a9ff0fe3a6e62b64a8237b4`,
  not a vendor signature. The installer only asked to create a temporary
  SDK directory. No license acceptance or redistribution clearance is
  implied. Keep the SDK, firmware and outputs local.
- Rootfs SHA-256: `3a722c9a695b144aa4bc0d64a4ec90e4a09e3d3c5899669547814beaaaa76673`.
  The SDK target and firmware copies of Qt Core and Network 6.8.2, glibc
  2.39 and libstdc++ 6.0.32 matched byte for byte. The command prints these
  hashes and checks them against each build's `runtime.sha256`.

The [build](../scripts/sim/build-qtwebapp.sh) starts from a fresh source
extraction and SDK installation in each offline, digest-pinned
`python:3.12-bookworm` container. CMake 3.31.10 uses the SDK toolchain,
GCC 13.4.0, GNU C++17, `-mcpu=cortex-a53+crc+crypto`,
`-mbranch-protection=standard`, Release (`-O3 -DNDEBUG` after the SDK's
`-O2`), no template engine, and install RUNPATH `$ORIGIN`. The command
compares `compile_commands.json`, `link.txt`, the type probe and both
library outputs. All matched byte for byte across clean runs.

- Release SHA-256 before installation:
  `c8e23bd0869d091e48f303983d94f7bd3f42a774bca7df935117dae111a5e8d2`;
  installed and stripped: `2efb97ee72e32b1559e267dbac9c35107993c279c1ba10185791465f59283b3c`.
  An earlier pair with `CMAKE_BUILD_TYPE=None` also reproduced but
  failed the full export comparison: five missing and 13 extra weak
  template functions. Release is the source project's documented setting.
- After a stock `/documents/` response, `/proc/<pid>/maps` showed
  `/usr/lib/libQtWebAppHttpServer.so.1.8.3` mapped executable by normal
  Xochitl. Their SHA-256 values were respectively
  `b674d4dec2a74efb094a050ee0542a70e2a66ad9a875e2be0189de394244c5ba` and
  `29b9896b07f59636d910d8a740f6562c502f676a1a70f8814459229d25cc5288`.
  The stock and Release library files and GNU build IDs differ.
- The [ELF check](../scripts/sim/qtwebapp_abi.py) found AArch64 ELF64
  little endian, BTI/PAC, the same RUNPATH, and the same six dependencies:
  QtWebAppGlobal, Qt6Network, Qt6Core, libstdc++, libgcc_s and libc. Xochitl
  uses `/lib/ld-linux-aarch64.so.1` and directly needs the matching SONAME
  `libQtWebAppHttpServer.so.1`. Both libraries export 308 matching symbols
  and resolve 192 strong imports by name and version (`Qt_6`, `Qt_6.8`,
  `CXXABI_1.3`, `CXXABI_1.3.9`, `GLIBCXX_3.4`, `GCC_3.0`, `GLIBC_2.17`).
  Xochitl requires 13 functions and three `HttpRequestHandler` COPY objects:
  typeinfo, static metaobject and vtable (24, 56 and 120 bytes).
- All six exported Qt metatypes matched in size and alignment, including
  `HttpRequestHandler` (16 bytes) and `HttpListener` (168), both aligned
  to 8. The separate GCC probe also reports `HttpServerConfig` 136,
  `HttpRequest` 272 and `HttpResponse` 64, aligned to 8. Those three
  measurements are **source only**.

#### What the control establishes

The verifier compares the raw bytes and 87 relocation records across all
eight exported QtWebApp vtables, by slot, target symbol and addend. They
matched, including the pure virtual slot in `HttpRequestHandler`. That
slot doesn't encode the callback's signature. In the [candidate source](https://github.com/reMarkable/qtwebapp/blob/b8e79f0f7b4aefd64b0f6a4b28a659a26cc96713/QtWebApp/httpserver/httpconnectionhandler.cpp)
the library constructs `HttpRequest` and `HttpResponse` and passes references
to `service`. Xochitl imports their accessors and response methods. It also
imports the `HttpServerConfig` and `HttpListener` constructors, so the size
of caller-provided storage matters. Matching vtables don't prove member
offsets, inline access, return types or the layout of those objects.

GNU `readelf` shows three loadable segments in stock versus two in the
original `/tmp/build` Release control.
Stock puts the notes, GNU hash, dynamic strings and dynamic table in a
separate segment. The `.text` starts differ by 64 bytes. The verifier
compares the complete sections without masking build IDs, padding or
address-dependent bytes:

- `.rodata`: identical, 5,273 bytes, SHA-256
  `ab2fc5f0d5a3dec40bfccd57f64346eccc47dbbf2798fffd3fb26dce8918fc20`.
- `.text`: 310 of 118,896 bytes differ. Stock SHA-256
  `24398bd93f2e618e035229476f06f1c3c76c6803cef9c033af75784458799889`;
  Release `34e271856794a50d75eef5e7bf39efb18d633d505b88bd2f8a17faea81442a94`.
  The [work-directory experiment](#exact-elf-check-without-qemu) below
  closes this difference without changing the source.

#### Exact ELF check without QEMU

`python3 -B -m scripts.sim.qtwebapp --check-stock-elf` runs a separate
pair of clean builds against the prepared rootfs. It never boots a guest.
Use the same Docker engine as `make docker-info`; on macOS prefix the
command with `DOCKER_HOST="unix://$HOME/.colima/remarkable-fb2/docker.sock"`.
It keeps both outputs in `target/qtwebapp/layout-*/{first,second}` and
**returns nonzero** unless the complete installed ELF matches stock. It
doesn't replace the original control or the library used by the upload tests.

We kept the SDK Release flags, GNU ld and strip 2.42.0.20240723, and
CMake's normal install and strip steps. We used the SDK target tuple
and Scarthgap's [work directory convention](https://github.com/openembedded/openembedded-core/blob/3c2f2b6f7af2bb743655859b64faae4786080cb9/meta/conf/bitbake.conf#L396-L407)
under `/tmp/yocto/build`, with source in `git` and build directory
`tmp/work/cortexa53-crypto-remarkable-linux/qtwebapp/1.8.3/build`.
This is an experiment, not a recovered vendor recipe. CMake automatically
adds the build-tree dependency directory to the [build runpath](https://cmake.org/cmake/help/v3.31/prop_tgt/BUILD_RPATH.html).
The longer path moved `.text` from `0xef80` to the stock `0xefc0`.
Installation still sets `$ORIGIN`. No address, padding, section or build
ID was forced or masked.

On 19 December 2026, **all 118,896 `.text` bytes matched stock** before
and after installation. The other executable sections, `.rodata`, both
relocation sections, `.data.rel.ro` and `.data` matched too. A separate
trial with Scarthgap's [relative build runpath](https://github.com/openembedded/openembedded-core/blob/3c2f2b6f7af2bb743655859b64faae4786080cb9/meta/classes-recipe/cmake.bbclass#L143-L146)
instead differed in 569 `.text` bytes. Applying its `-DNDEBUG` Release
setting over SDK `-O2` and `CMAKE_NO_SYSTEM_FROM_IMPORTED=1` produced a
shorter 108,720-byte `.text`. These trials used the same Makefiles generator.

The complete file **did not match**. The installed experimental library
was 267,512 bytes, SHA-256
`dd7ff9f7108ac905a38c20f7a9e0606ac8b4867640afd50c130a56a4d792cfdd`,
build ID `bd218072b6e069d932553bc7ae1825aa39b556d1`. Stock was 360,352
bytes. The first two `PT_LOAD` headers matched, but only stock had a
third read/write segment at file offset `0x50000`. Four file-backed
allocated sections differed: `.note.gnu.build-id`, `.dynstr` (26,137
stock versus 26,131 rebuilt bytes), `.dynamic` and `.dynsym`. The 310
different bytes in `.dynsym` were in the ELF64 symbol section-index
field, not in code. Loader metadata still matters. Matching code for
this build doesn't establish the vendor's packaging steps, the exact
headers used by Xochitl or safe replacement.

The pinned SDK's 58,662 archive entries contained no QtWebApp headers,
matching library or separate debug files. The [vendor source index](https://developer.remarkable.com/links#public-source-code),
public reMarkable Yocto recipes and firmware notices checked didn't identify
a 3.27.1.0 source offer or build recipe for this library. To close the gap,
obtain a vendor mapping from stock build ID
`536d8cdbc920e471116ebbf9797b87879aa32466` to its source revision, patches
and ABI-affecting settings, plus matching DWARF or authoritative type layout
records for the library and Xochitl-facing headers.

The reproducible control is suitable as a baseline for a standalone harness
compiled against the same source. Replacing the stock library remains
blocked by the missing evidence above.

### Isolated ARM64 upload test

Run `make qtwebapp-test` with the same Docker, `gh` and `curl` prerequisites
as the [build control](#unmodified-qtwebapp-build-control). This test needs
no firmware, QEMU, `dist/`, Librarian or signing material. It rebuilds and
checks the unmodified Release library against the recorded SHA-256. The
[test client](../scripts/sim/upload/exercise.py) and
[application handler](../scripts/sim/upload/upload.cpp) run inside the
offline Linux ARM64 container. For each request the client opens a
loopback connection, closes the listener and passes the accepted socket
to the application. The converter fault tests use separate processes.
The [transaction tests](#destination-aware-recording-controller) and
Chrome fixture use persistent sessions. No port is published.

The client posts one `file` part to `/upload`. The fixture accepts the
specific browser-style framing it generates, with `Content-Length` and a
part `Content-Type`. It retains the MIME type because QtWebApp doesn't
expose it, then checks the filename, size and hash against the actual
`HttpRequest` temporary file. For `.fb2`, the handler requires exactly one
`X-FB2-Destination` (`root` or a lowercase folder UUID). Only the test
controller binds an import to this value. **This header does not establish
where Xochitl would import a book.** Native uploads don't need it.

The handler runs the locked ARM64 `fb2-convert` on that file. A separate
[ARM64 test executable](../scripts/sim/upload/check-epub.rs) built in a
scratch Cargo workspace uses the existing [EPUB validator](../src/fb2d/epub.rs)
to check ZIP entries and CRCs, mimetype, container, OPF, manifest and spine.
The adapter rewinds the file, verifies the bytes and passes an owned copy
to the recorder with the `.epub` name, MIME type `application/epub+zip`
and actual byte count. A private channel returns the recorded bytes
separately from the HTTP receipt. Only a
successful recording returns HTTP 201. This is a test consumer, not a
document import.

On 19 December 2026 all nine single-request groups passed. `SampleFB2.fb2`
uploaded as `Море.1.Fb2` reached the recorder once as `Море.1.epub` for
each destination. The UUID run recorded 33,583 bytes, SHA-256
`f3c75ea95a4c79a65a207779a3f12bd02450b28f36a9c929b99a3beef3b6a87e`.
The test checked the original hash, the recorded length and SHA-256 against the actual
bytes, ZIP integrity, title and chapter text. Output hashes vary by run.
Reposting the generated EPUB and passing binary PDF and RMDOC fixtures
preserved their names, types and bytes. The latter two test transport,
not PDF or RMDOC readability.

The fixture caps input at 1 MiB, output at 4 MiB, filenames at 240 UTF-8
bytes and temporary storage at 16 MiB on a private tmpfs. It allows two
seconds to receive a request and three seconds total for conversion and
validation, with a 256 MiB address-space limit per child. A process lock
protects scratch recovery. The tests cover malformed FB2 and multipart data,
invalid destinations, oversized input, converter failure and timeout,
bad ZIP and spine, file-size enforcement, low space, concurrent work,
disconnect and recorder refusal. Failures before handoff produced no
recorder call. Killing the adapter with a stalled test converter left
partial files; the next process reclaimed only its private active directory
and preserved an unrelated sentinel. Container removal discards the tmpfs.

These faults test cleanup in the container, not recovery after power loss
on a tablet.

### Destination-aware recording controller

`make qtwebapp-test` also exercises the [fake controller](../scripts/sim/upload/controller.h).
Its contract is **import into this still-live parent in one operation or
refuse before handoff**. This is a capability we need from a real controller,
not one we found in Xochitl.

The [session driver](../scripts/sim/upload/session.py) passes multiple
accepted sockets to one ARM64 process. Two Qt workers share a directory
and in-memory document store. Private control sockets pause workers at
request headers, listing completion, before commit or after commit. They
also let the test change the directory and inspect records independently
of HTTP replies. None of these controls is a web route.

At the end of the headers, the worker captures the supplied parent and
the directory revision. It receives the remaining multipart bytes, runs
the real converter and validates the EPUB outside the commit lock. At
commit, the controller checks capability, revision, the parent chain to
root, capacity and whether the peer has disconnected. It saves the bytes
and parent in the same critical section. Any directory mutation invalidates
outstanding selections, including unrelated edits and delete/restore.
Native pass-through records have no inferred parent. The last listing is
diagnostic only.

The ten transaction checks cover:

- Root and **Books/Fiction** uploads on different connections, a split
  body, navigation and prefetch. Two validated EPUBs held before commit
  finished in reverse order with one record each in the requested parents.
  A late listing and an overlapping native RMDOC didn't redirect FB2.
- Missing, moved or deleted parents, a trashed ancestor, failed lookup,
  stale revision and loss of the controller capability. These produced
  zero handoffs. Disabling the capability also refused root FB2; the
  untagged PDF still passed through.
- A precommit disconnect or wait timeout left no record. A delayed
  response, lost reply or timeout **after** commit left exactly one
  record, with no retry or move. A 504 alone can't tell these outcomes
  apart. The tests verified stored names, parents, byte counts and hashes
  after request files were gone and checked that scratch space was empty.
- A third simultaneous request was refused with 503 instead of queued.
  The fake store caps retained data at 32 records or 16 MiB. Filling the
  record limit caused a refusal without evicting earlier records. Commit
  lock acquisition is bounded at 250 ms and each test barrier at 1.5 s.

This model can't detect an already stale but valid UUID sent by a client,
or a disconnect racing the final check. It provides neither durable
recovery nor deduplication of a new POST. The recorder lives only for
the session. The tests don't move stock documents, serialize other clients
or change the [observed stock behavior](#stock-destination-check).

### Isolated JavaScript test

`make test-node` runs the legacy relay callback check and six tests of
[native-import.js](../scripts/sim/native-import.js). To run just the six,
use `node tests/test_native_import.js`. With a prepared Paper Pro 3.27.1.0
image, run all seven from the repository root:

```sh
state=${REMARKABLE_FB2_STATE:-/var/tmp/remarkable-fb2}
image="$state/eink-emulator/firmware/remarkable-paper-pro/rootfs.img"
debugfs -R 'cat /usr/share/remarkable/webui/assets/index.js' "$image" |
  node tests/test_native_import.js --stock-stdin
```

All seven passed. The [tests](../tests/test_native_import.js) simulate
picker and drop events, delegate stock formats in mixed batches and check
that the original FB2 filename and bytes survive a Node multipart round
trip. The optional test evaluates only the picker and provider from the
[pinned bundle](#usb-drag-and-drop-review-before-hardware) before and after
the in-memory change. Unknown assets or a missing readiness flag leave
the page unchanged. Node supplies fake React hooks and a mock `fetch`.
These Node checks alone don't run a browser or contact the recorder.

The callback treats HTTP 201 as handler acceptance only. It reports
HTTP 422 as a rejection and HTTP 202, a lost reply or a late 201 after
abort as unconfirmed, without retrying. It doesn't verify a UUID, a
folder or a stored book. The [legacy relay](#import-or-drop-an-fb2)
uses different receipts.

### Connected Chrome and ARM64 fixture

Run `make qtwebapp-browser-test` with the [ARM64 test prerequisites](#isolated-arm64-upload-test),
the prepared Paper Pro 3.27.1.0 rootfs, Node 22, npm and a local Google
Chrome installation. The command installs `playwright-core@1.66.1` in
its temporary directory and removes it on exit. It reads the hash-pinned
JavaScript bundle with read-only `debugfs` and passes the bytes through
stdin to the Node [picker](../tests/test_native_import.js) and
[destination](../tests/test_native_destination.js) tests and the
[connected fixture](../tests/qtwebapp_browser.js). It doesn't save the
bundle, start QEMU or mount firmware in the build container.

After the ARM64 test groups, Playwright opens a fresh headless Chrome
profile. An ephemeral `127.0.0.1` server supplies a minimal HTML shell,
the full pinned JavaScript bundle and synthetic **Books/Fiction** listings.
The page can fetch only from the same origin. The test first serves the
stock bundle, then the in-memory version from `nativePage` with test
readiness enabled. Chrome runs the page's React components, `File`,
`FormData` and `fetch` implementations. The server checks a copy of each
multipart body against the original file and forwards the **unchanged
body and boundary** with the browser's headers over Docker stdio.
The offline ARM64 fixture passes the request through QtWebApp and returns
the actual handler status and receipt. The host never converts the file.

On 19 December 2026, Chrome 159.0.8154.59 passed these checks:

- The stock Import button rejected FB2 with no POST. After enabling the
  fixture, the file chooser sent `Море.Fb2` with `root`. The recorder saw
  one `Море.epub`.
- In **Books/Fiction**, a Playwright file drop sent `Doc.pdf` via the stock page
  callback, unchanged and without an FB2 header. `Drop.fb2` followed
  with the folder UUID and produced one `Drop.epub`.
- Both valid FB2 requests carried the original sample bytes and filenames.
  The ARM64 `fb2-convert` produced both EPUBs. Before forwarding the
  recorder's HTTP 201 to Chrome, the fixture verified length, hash, ZIP
  integrity, OPF, title and chapter text. Selecting malformed `Broken.fb2`
  returned 422 with no recorder call or retry. The private job directory
  was empty after each request.

This connects the browser to the **recorder**, not Xochitl. Playwright
supplies files to Chrome's chooser and dispatches a browser drop; it
doesn't test a physical desktop drag. The listing fixture doesn't store
documents. The test compares the receipt with the persistent recorder's
saved parent and bytes, not with a tablet library.

### Folder selection and prefetch

All four [destination tests](../tests/test_native_destination.js) passed
as part of `make qtwebapp-browser-test`. These are [Node request traces](../scripts/README.md#usb-folder-check-host-only)
with the pinned page's store and mocked HTTP, not live Xochitl sessions:

- With root still selected, the page prefetched a child folder last.
- A late root listing overwrote a newer folder selection in the store.
- A 404 on the folder listing stopped the stock EPUB upload before POST.
- While an FB2 request retained its original folder header, navigation
  and a second simulated tab's stock EPUB upload proceeded at root.
  The test injected a 409 refusal. No controller checked the destination.

Even one tab can list a folder the user didn't select. The last listing
isn't a safe substitute for the intended parent, even at root.

### Native USB integration gate

**Failed gate: safe integration with normal Xochitl.** We stopped before
activation on 19 December 2026 for three reasons:

- The [build control](#what-the-control-establishes) couldn't establish
  stock source provenance or the firmware layouts of `HttpServerConfig`,
  `HttpRequest` and `HttpResponse`. Matching exports aren't enough.
- The standalone adapter calls a recorder, not the Xochitl upload handler.
  The Node fixture supplies readiness as a flag. There is no tested way
  to load the adapter and serve the page only during an enabled USB
  session, check converter readiness and restore stock behavior on failure.
- The callback snapshots the [page's folder state](#folder-selection-and-prefetch)
  at selection or drop. Only the [fake controller](#destination-aware-recording-controller)
  atomically validates and uses it. The [stock destination check](#stock-destination-check)
  showed that the header didn't bind the parent. [Serializing cooperating
  clients](#serialized-stock-uploads) worked only within their shared lock.
  A [timed-out upload](#stock-upload-comparison) still committed.
  Require the selected parent or refuse before handoff. The stock 201
  omitted the UUID. Don't retry an uncertain import or move it afterward.

Other results for this prototype:

- **Passed:** `make test-host` (126 tests), `make test` (35 Rust tests),
  `make test-node`, `make qtwebapp-test` (19 groups),
  `make qtwebapp-browser-test` and `make fmt-check clippy`.
- **Blocked with Xochitl:** direct FB2 uploads and browser picker and
  drop over the stock USB session, two tabs, duplicate and lost-response
  handling, persistence and rollback. Packaging also requires
  redistribution clearance.
- **Skipped:** `make test-notices`, `make package-lint`, package builds
  and tests of browser import, upgrade and removal on an installed
  candidate for this path. Hardware remains untested.

### What the earlier tests covered

On 16 December 2026 the working tree based on
[ea13b56](https://github.com/xxKRASHxx/reMarkable-fb2/commit/ea13b56)
passed 35 Rust tests and built both ARM64 musl binaries. The tests covered
Cyrillic UTF-8 and Windows-1251, chapter targets, notes, covers, 1,024
illustrations, malformed files, duplicates, drive removal, interrupted
jobs, migration and explicit cleanup. Rust registration and lifecycle tests
used a mock library.

All 16 Python web tests and the separate Node callback check passed.
The 20 native host tests passed, including broker failures, restarts,
deferred retirement on scratch ext4 images, backup failure, annotations
and deleted samples. They never opened a saved disk. The [Vellum
lifecycle](vellum.md#verified-artifacts) used a disposable Paper Pro.

On isolated Paper Pro, reMarkable 1 and reMarkable 2 disks, a web-uploaded
EPUB kept its UUID after reboot. We tested native Rust conversion only on
Paper Pro. The [earlier reader demo](https://github.com/xxKRASHxx/reMarkable-fb2/commit/1c68c08)
predates the shared inbox. Its [pen marks](#reading-and-recovery-checks)
and the [HTTP results](#headless-web-check) cover different paths.

### Remaining disposable checks

1. In the [native demo](#reproduce), wait for both readiness messages and
   `FB2 enabled for Import and drop.` Use a new FB2 in the live browser
   picker and drag-and-drop. Try mixed selections, two tabs and navigation
   during upload. Check concurrent stock uploads separately: the native
   route has no explicit parent field.
2. Open the new EPUB in **My files**, annotate it and move it. Check for
   one native payload, one resolving private link, one original and one
   receipt. Resubmit the same bytes through another source. Check UUID,
   location, position, notes and private bytes after restart, Trash and
   restore. Use a scratch copy for tests that need to survive a reboot.
3. Interrupt conversion, registration and archive publication separately.
   Check [recovery](#private-library-and-recovery) without a second
   registrar call. Test deliberate reimport only on a disposable copy
   after independently confirming permanent deletion.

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

- The unmodified page's `importFiles` callback checks lowercased filename endings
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

The [simulator overlay](#import-or-drop-an-fb2) depends on the localhost
serial relay. It does not establish that a physical tablet can publish
browser uploads into the private inbox. The [drive adapter](#read-only-drive-import)
is a separate filesystem reader. Emulated USB networking is not evidence
that a tablet can power, mount or read removable storage.

**Stop for approval.** [Native USB integration](#native-usb-integration-gate)
is blocked. The target uses only the existing USB session and `/upload`,
with no bridge, new listener or sync changes. Hardware testing would also
require a backed-up, unpaired device and an agreed rollback plan.

## Disposable KOReader experiment

**Simulator only.** My files opens the original FB2 in KOReader with one tap.
Xochitl still thinks the book is a notebook. Don't use this for a synced
library or as an installer on a tablet.

Requires a prepared emulator with the selected 3.27.1.0 firmware base,
`gh`, `tar` and `unzip`. Use `paperpro`, `remarkable2` or `remarkable1`.
From the repository root, download the pinned releases into the ignored
`target/` directory. The launcher checks their SHA-256 before unpacking.

```sh
gh release download v19-23052026 -R asivery/rm-xovi-extensions -p 'xovi-*.tar.gz' -D target --skip-existing
gh release download v0.5.3 -R asivery/rm-appload -p 'appload-*.zip' -D target --skip-existing
gh release download v2026.07.1 -R koreader/koreader -p 'koreader-remarkable-*.zip' -D target --skip-existing
scripts/simulator.sh koreader paperpro
```

The test starts from the firmware base with a fresh home partition, not the
saved library. It stages only the three samples plus a second FB2, *Mountain
Test*. The two FB2 UUIDs go into [the QML patch](../scripts/sim/guest/fb2-open.qmd).
Normal simulator commands do not install this KOReader experiment.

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
serial port. Type `exit` to resume web access. Xochitl owns
`/home/root/.local/share/remarkable/xochitl/`. Back up the private originals
and receipts separately from the native files. For a temporary guest copy:

```sh
tar -C /home/root/.local/share/remarkable -czf /tmp/xochitl-backup.tgz xochitl
tar -C /home/root/.local/share -czf /tmp/fb2-backup.tgz remarkable-fb2
```

The second command applies only to a guest with a private inbox. Both
archives stay inside the guest. For a persistent backup,
run `poweroff` in the guest before copying its machine directory on the host.
