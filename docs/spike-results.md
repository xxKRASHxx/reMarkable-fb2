# Paper Pro spike results

Firmware, from `cat /etc/os-release` on the Paper Pro (`ferrari`) guest:

| Field | Value |
| --- | --- |
| `PRETTY_NAME` | Codex Linux 5.7.121 (scarthgap) |
| `VERSION` | 5.7.121 (scarthgap) |
| `IMG_VERSION` | 3.27.1.0 |
| xochitl | `heads/releases/3.27-snorlax` `3c369e2` |
| device | `remarkable-ferrari` |

These results are this firmware only. Paper Pro Move still has to be checked on a device. S3 and S5 stayed out. S6 was not run: XOVI is not in the image, and the simulator has no network, so Vellum cannot download it.

`/home/fb2d` was checked after masking `sleep.target`, `suspend.target`, and `hybrid-sleep.target` with `systemctl mask --runtime`. The hash was `d0a0eafdb9c3813d1650fb90e620dec8d68791e4e35996161d875a4734ce9ead` (558088 bytes) at the start and again after the experiments. The masks are runtime only. The next boot has to mask those targets again before trusting `/home/fb2d`.

The library backup is `/tmp/xochitl-backup.tgz` (46704 bytes) and a second copy at `/home/root/xochitl-backup.tgz`. `/tmp` does not survive a reboot.

## S1 — unknown `fileType`

Entry `5b1e0001-fb2a-4a11-8c01-000000000001`, visible name `S1 unknown type`. The payload is a small EPUB at `<uuid>.epub`. `.content` was exactly `{"fileType":"fb2"}`.

It did not appear while xochitl was already running. After `systemctl restart xochitl` it appeared in My files. The icon is the notebook icon, with the subtitle `Page 1 of 0` (later `Page 1 of 1`). The log says:

```
Read fileType is undefined, falling back to Notebook
```

Opening it logs `Factory: unknown key ''` and `no renderer possible for file type:` with an empty type, then `bad page, 0, document has 0 pages`. The screen is a blank notebook. Opening rewrites `.content` and sets `"fileType": "notebook"`. The `.epub` bytes are left in place.

An unknown type is listed, and xochitl immediately treats it as a notebook. `fileType` `fb2` does not survive an open. Strategy B (a real FB2 entry) needs a hook that keeps the type. A plain EPUB entry is what this firmware already lists and opens.

## S2 — extra `<uuid>.fb2`

Entry `5b2e0002-e9ab-4a11-8c01-000000000002`. `.content` started as `fileType` `epub` with margins, scale, and an identity transform. After restart, xochitl kept `fileType` `epub`, set `documentMetadata.title` to `Spike Sample`, `originalPageCount` and `pageCount` to 3, and wrote:

- `pages`: three UUIDs, plus `redirectionPageMap` `[0, 1, 2]`
- `<uuid>.epubindex`
- `<uuid>.pdf` (17613 bytes)
- `<uuid>.pagedata` (`Blank` once per page)
- a thumbnail per page

The library row shows the first page and `0% read`. Opening it shows the EPUB text (`Alpha Page`, then `Beta Page`, `Page n of 3`).

A 14-byte `<uuid>.fb2` (`spike sidecar`) was added beside that entry. It was still there after restart, open, rename, and move. The journal has no line about that file.

Rename from the selection bar changed `visibleName` to `Renamed`. Move created folder `7c6a24b8-8630-4c1f-807d-b56bd6dd00f0` (`Folder`) and set the entry's `parent` to that UUID. Both updates are in `.metadata`. No error lines were logged for either action.

The reader is unstable on this run. A drag across a line of text made the document worker exit, and the UI said `'S2 epub' closed unexpectedly`. A later open exited the worker again after about five seconds. xochitl itself stayed up (`NRestarts` did not move for those exits). There is no kernel segfault in `dmesg`.

## S7 — pickup without a restart

Entry `5b7e0007-aaaa-4a11-8c01-000000000007`, visible name `S7 live`, `.content` `{"fileType":"epub"}`, parent `""`, written while xochitl was on screen.

It did not appear in My files. Leaving the folder and returning to My files did not show it either. After `systemctl restart xochitl` it is in My files, labeled `S7 live` and `0% read`, with a generic book icon (the minimal `.content` has no rendered page thumbnail).

No reload other than a restart showed up. The tests were: wait, and navigate back to My files.

## S4 — highlights and position

A highlight was not created. The selection drag is the drag that closed the reader in S2, and `lastOpenedPage` in `.metadata` stayed `0` after the book had been shown on page 2. No highlight directory or highlight object was written.

What is on disk for a working EPUB, before any highlight:

| File | Role seen here |
| --- | --- |
| `.content` `pages` | one UUID per rendered page |
| `.content` `redirectionPageMap` | index into `pages` |
| `.metadata` `lastOpenedPage` | integer, still 0 after viewing page 2 |
| `.epubindex`, `.pdf`, `.pagedata` | generated beside the original `.epub` |

The original `.epub` was then replaced with the same book plus `p { line-height: 1.4; }` in the first chapter's `<head>`. SHA-256 of the new file: `08600aa5128cfbc6e0535c3a58dab90ac8470c7bc5be8922695652526eb85df6`. After another restart, `.content` (mtime unchanged, `sizeInBytes` still `21000`), `.epubindex`, and `.pdf` were not rewritten. The three page UUIDs are the same because xochitl did not re-read the EPUB. Highlight survival across a structure-preserving swap was not measured.

## S8 — crash loop

`xochitl.service` plus the drop-in `xochitl-service-override.conf`:

| Setting | Value |
| --- | --- |
| `Restart` | `on-failure` |
| `RestartUSec` | 100ms |
| `RestartMode` | `direct` |
| `WatchdogUSec` | 1min, signal 6 (`SIGABRT`) |
| `StartLimitIntervalUSec` | 10min |
| `StartLimitBurst` | 4 |
| `StartLimitAction` | `none` |
| `OnFailure` | `emergency.target` and `remarkable-fail.service` |

`remarkable-fail.service` is not installed (`systemctl cat` fails). `systemctl restart` does not increment `NRestarts`. A caught `SIGSEGV` and then `SIGKILL` did. After those two deaths `NRestarts=2`, the service was `active`, and `emergency.target` was `inactive`. The guard signal on this firmware is `NRestarts` climbing toward the start limit of 4 failures in 10 minutes, after which `OnFailure` pulls in `emergency.target`.
