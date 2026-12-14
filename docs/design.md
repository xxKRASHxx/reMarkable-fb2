# High-level system design

Status: draft · Target: reMarkable Paper Pro Move (first)

## 1. Goal

Let the user add `.fb2` books through the device's native channels and have them appear in
the native library (home screen) alongside EPUB and PDF, opening in the built-in reader.

### Non-goals (v1)

- A new FB2 rendering engine inside xochitl. FB2 is converted to EPUB and rendered by the
  built-in EPUB reader.
- FB2 ingestion through reMarkable's official cloud, desktop/mobile apps, or Send to
  reMarkable/email. These are server- or client-side and outside our control; the design
  leaves room to add them later (see §4.1).
- Devices other than the Paper Pro Move. Device-specific code is isolated so the Paper Pro
  can follow; rM2 (32-bit ARM) is deferred.

## 2. Constraints and assumptions

- xochitl (the native UI) is closed source. All integration goes through XOVI
  (LD_PRELOAD extension framework with function hooks) and qt-resource-rebuilder/qmldiff
  (QML patches).
- Hooks depend on firmware-specific internals and may break on every OS update.
- The native library lives in `/home/root/.local/share/remarkable/xochitl/` as
  UUID-named files (`.epub`/`.pdf`, `.metadata`, `.content`, plus xochitl-managed
  sidecars). Community scripts register documents by writing these files and restarting
  xochitl. *To be verified on target firmware.*
- Everything runs on the device; no desktop tooling is required.
- Distribution and lifecycle via Vellum (install, update, `postosupgrade` hook).

## 3. Architecture

Logic lives in a separate background service. Hooks inside xochitl are kept thin so that a
bug in conversion or bookkeeping can never crash the UI, and so that the system degrades
gracefully when hooks are disabled.

```mermaid
flowchart LR
  subgraph Channels
    USB[USB web interface]
    RFC[rmfakecloud]
    FUT[Official cloud / email<br/>future adapters]
  end

  subgraph xochitl process
    H1[Upload hook]
    H2[Notice hook]
    H3[Context-menu actions<br/>QML patch]
  end

  subgraph fb2d background service
    ING[Ingestion adapters]
    CONV[Converter<br/>FB2 → EPUB]
    REG[Library registrar<br/>pluggable strategy]
    ST[(State store)]
    BK[Backup manager]
    GUARD[Firmware guard]
  end

  LIB[(xochitl library dir)]
  BAK[(Backup dir<br/>outside library)]

  USB --> H1 --> ING
  RFC --> ING
  FUT -.-> ING
  ING --> CONV --> REG --> LIB
  REG --> ST
  BK --> BAK
  REG -- events --> H2
  H3 -- commands --> REG
  GUARD -. enables/disables .-> H1 & H2 & H3
```

### 3.1 Components

**Background service (`fb2d`, working name).** Owns all state and logic. Runs as a systemd
service installed by Vellum. Built and tested with `make build` and `make test` in the dev image (see the root README).

**Ingestion adapters.** One adapter per channel, all implementing the same interface:
receive a file, validate it, hand it to the pipeline. v1 adapters: USB web interface and
rmfakecloud. Official cloud and email are future adapters behind the same interface.

**Converter.** Static AARCH64 binary that turns FB2 (and `.fb2.zip`) into reflowable
EPUB 3. Requirements:

- *Deterministic*: the same input always yields the same structure (file splitting,
  element IDs, ordering), so re-conversion keeps annotations aligned.
- *Version-stamped*: converter version written into the EPUB metadata and the state store.
- *Device-friendly styling*: relative units, real margins, no fixed layout, no viewport
  or `@page` rules, safe wrapping for long words.
- Embedded base64 images extracted into the EPUB; footnotes and sections preserved.

**Library registrar.** Writes and updates library entries. Two strategies, chosen after the
spike (see `spike-plan.md`):

| Strategy | Library shows | Needs a native hook? |
| --- | --- | --- |
| A. Plain EPUB entry | EPUB with the book title | No |
| B. True FB2 entry | `.fb2` entry; opening redirects to the converted EPUB | Yes (library model and open path) |

Strategy A is also the degraded-mode fallback when hooks are disabled.

**State store.** Per book: source file, content hash, UUID, converter version, structural
fingerprint, backup references. Storage format TBD (small embedded DB or JSON).

**Backup manager.** Before an annotation-breaking re-conversion, snapshots the old EPUB plus
the book's annotation and position files into a backup directory *outside* the xochitl
library (so it is neither indexed nor synced). Provides restore.

**Firmware guard.** Decides whether hooks run after an OS update (see §5.4).

**Thin hooks (inside xochitl).**

- *Upload hook*: lets the USB web interface accept `.fb2` and forwards it to the service.
- *Notice hook*: shows native-style notices ("Couldn't convert …", "Annotations backed
  up for …").
- *Context-menu actions* (QML patch): "Re-convert", "Restore previous version".

Hooks talk to the service over local IPC. Candidate: `xovi-message-broker`; alternative:
a Unix socket. *To be evaluated.*

## 4. Data model

For each FB2 book the library directory holds:

```
<uuid>.epub        converted book (rendered by the native reader)
<uuid>.fb2         original, kept next to the entry
<uuid>.metadata    visibleName, parent, type, lastModified, ...
<uuid>.content     fileType and xochitl-managed content info
<uuid>.*           other sidecars created by xochitl (annotations, caches, index)
```

Whether xochitl tolerates the extra `<uuid>.fb2`, and how the sync service treats it, is
a spike item.

### 4.1 Extensibility points

- New ingestion channels: add an adapter.
- New library presentation: add a registrar strategy.
- Cloud sync behaviour: a configurable sync policy (see §6).

## 5. Key flows

### 5.1 Ingest and register

1. A channel delivers `book.fb2`.
2. Adapter validates (well-formed XML, size limit) and computes a content hash.
3. If the hash is already known, stop (duplicate).
4. Converter produces an EPUB in a temporary location.
5. Registrar assigns a UUID, writes `<uuid>.epub`, `<uuid>.fb2`, `.metadata` (title from
   FB2 `<title-info>`), `.content`, and records the book in the state store.
6. Registrar asks xochitl to pick up the change (restart, batched; or a lighter reload if
   the spike finds one).
7. Notice hook reports success or failure.

### 5.2 Converter upgrade (re-conversion)

1. After an upgrade, books with an older converter version are marked stale.
2. For each stale book: convert from `<uuid>.fb2` to a temporary EPUB.
3. Compare structural fingerprints (element IDs + per-paragraph text hashes).
4. If anchors are preserved: swap `<uuid>.epub` in place, keep UUID, metadata and
   annotations, clear derived caches so xochitl rebuilds them.
5. If anchors would shift: back up old EPUB + annotations, then swap anyway, and show a
   notice with a "Restore previous version" action.

### 5.3 Deletion and cleanup

When a book is deleted in the native UI, the service detects the orphaned `<uuid>.fb2`
and state entry and cleans them up. Detection mechanism depends on spike results.

### 5.4 OS update

1. Vellum `postosupgrade` reinstalls the service and hooks.
2. Hooks are attempted on the new firmware even if not verified.
3. **Crash-loop guard**: repeated xochitl restarts within a short window disable all hooks
   and restart xochitl in plain mode.
4. **Self-check**: after startup, verify the library loads and test entries appear; on
   failure, disable hooks.
5. With hooks disabled, the service keeps running using registrar strategy A. FB2 still
   appears as EPUB; only native FB2-specific UI is lost.
6. A documented manual path boots without XOVI for recovery.

## 6. Configuration

- Inbox/staging paths, size limits.
- Registrar strategy (A/B), set after the spike.
- Cloud sync policy: *undecided*. Until decided, assume library entries may be synced by
  the device's sync service.
- Logging level. Logs are always written in the background; the user-facing surface is
  native notices and actions only.

## 7. Risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| xochitl hides unknown `fileType` | Strategy B impossible without deeper hooks | Spike S1; fall back to A |
| Extra `<uuid>.fb2` breaks indexing or sync | Library errors, sync failures | Spike S2/S3; move originals out if needed |
| Highlight anchors not stable across EPUB swaps | Annotations lost on re-conversion | Deterministic converter, fingerprinting, backups |
| Firmware update breaks hooks | UI crash loop | Crash-loop guard, self-check, degraded mode |
| Library entries synced unintentionally | Converted books uploaded to cloud | Decide sync policy; spike S3 |
| Writes while xochitl is indexing | Corrupted library state | Write-then-reload sequencing; backups |
| Reverse-engineering terms | Legal exposure | Check reMarkable terms and local law |

## 8. Open questions

- Registrar strategy A vs B (spike).
- Cloud sync policy.
- IPC mechanism between hooks and service.
- Converter size budget. Language is Cargo (see D13).
- State store format.
- Lighter alternative to restarting xochitl.
