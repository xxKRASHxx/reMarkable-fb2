# Vellum packages on Paper Pro

On 16 December 2026 a disposable **Paper Pro (Ferrari), 3.27.1.0** passed
the [signed APK lifecycle test](#lifecycle-checks). Vellum installed
`remarkable-fb2` 0.1.0_alpha-r0, upgraded it to r1, re-enabled it twice,
removed it, reinstalled it and purged it. Xochitl still listed the converted
EPUB under its original UUID after purge.

The [recipe](../src/packages/remarkable-fb2/VELBUILD) requires `rmpp` and
`remarkable-os>=3.27.1.0 remarkable-os<3.27.1.1`. This covers just the tested
four-part firmware build. Vellum [detects the board](https://github.com/vellum-dev/vellum-cli/blob/v0.3.3/src/device/detect.rs)
and [generates virtual packages](https://github.com/vellum-dev/vellum-cli/blob/v0.3.3/src/apk/package.rs).
Paper Pro Move (`Chiappa`, `rmppmove`, also provides `rmppm`) doesn't provide
`rmpp`. Neither do reMarkable 1, 2 or Paper Pure. ARM64 alone is insufficient.
No physical device, other firmware build or other model passed this test.

## Removal and purge

`vellum del remarkable-fb2` removes the service and package files but
keeps the private importer directory for a later reinstall. The underlying
apk tool prints `Purging remarkable-fb2` even for ordinary removal. Only
`vellum purge` sets `VELLUM_PURGE=1` for the removal hook.

**Back up the entire private directory before `vellum purge remarkable-fb2`.**
Purge deletes `/home/root/.local/share/remarkable-fb2`, including original
FB2 files, receipts, unfinished jobs, submissions and rejected files. It
unlinks private links without deleting their targets. Native books and
annotations belong to Xochitl and stay in its separate library. Without
the receipts, a future submission of the same bytes can create a duplicate.

## Activating registration

The [service](../src/packages/remarkable-fb2/fb2d.service) runs independently
of Xochitl. It waits for the installed XOVI broker and Librarian before
registering a [closed inbox submission](simulator.md#inbox-and-job-state).
Installing extensions doesn't load them into a running Xochitl. In the
disposable guest we run the Vellum-provided
[`/home/root/xovi/start`](https://github.com/asivery/rm-xovi-extensions/blob/v19-23052026/xovi-setup/start).
It restarts Xochitl and uses a temporary mount for the configuration, so
activate XOVI again after a reboot. The package doesn't force a UI restart
or override a user's choice to run stock Xochitl.

If a converted book stays queued, check `journalctl -b -u fb2d` and run
`/home/root/.vellum/share/remarkable-fb2/native-register.sh --ready`
with no other broker client active. Status 75 means the probe couldn't
confirm readiness. If `registering` already exists, follow the
[recovery checks](simulator.md#private-library-and-recovery) before taking
any action.

## Reproduce

Follow [development setup](../README.md#development) (`brew bundle` on
Apple Silicon). From a trusted checkout with `gh` and `curl` available:

```sh
make package-lint
make package
make package-test
```

`make package-test` builds two signed ARM64 revisions, runs
`scripts/simulator.sh prepare` and then `python3 -B scripts/smoke-vellum.py`.
The last command alone reruns the guest test with `base.apk`, `upgrade.apk`
and `vellum-dev.rsa.pub` already in `dist/vellum-test/`. Never copy the
private signing key to the emulator.

Preparation builds the pinned [emulator](https://github.com/katadelos/eink-emulator/tree/a991abe423b6f01eb46abe8b36aa759d77ff5d56)
and prepares the [3.27.1.0 Ferrari SWU](https://remarkable-software.s3.us-east-2.amazonaws.com/remarkable-production-image-3.27.1.0-ferrari-public.swu)
(SHA-256 `2a140a2200c0b770f5e152f32bd8184ca45dab1cc9bae08f0e9d2e9c782d82e3`).
The guest gets a fresh home on a temporary disk made from the firmware
base. It needs no saved machine, `make dist` or `native-assets`. The only
book staged from the host is the bundled `SampleFB2.fb2`, checked by hash.

The [test](../scripts/smoke-vellum.py) needs network access on the host.
It downloads the complete signed index, selected APKs, [Vellum CLI and
bootstrap v0.3.3](https://github.com/vellum-dev/vellum-cli/releases/tag/v0.3.3),
[apk-tools v3.0.7](https://github.com/vellum-dev/apk-tools/releases/tag/v3.0.7)
and the [repository public key](https://github.com/vellum-dev/vellum/blob/ed63966a337ab027eecfa2df768383a2edd83c06/keys/packages.rsa.pub).

The [guest](../scripts/vellum-guest.sh) runs the offline bootstrap. An initial
empty-cache warning is expected before it switches to the local copy of the
stable feed. Vellum detects `reMarkable Ferrari`, generates `rmpp-1.0.0-r0`
and `remarkable-os-3.27.1.0-r0` (provides `/bin/sh`), then verifies and
installs the six signed dependencies below.

### Lifecycle checks

1. `vellum add` must reject the base APK as untrusted. After adding only
   the development public key, verify both APKs. In a scratch copy of the
   installed package database, apk must accept the real target and reject
   `rmppmove`, 3.27.0.9 and 3.27.1.1 for the expected dependency conflicts.
   These are solver checks, not boots of other models or firmware.
2. Install the base APK through Vellum. Check the enabled, running systemd
   service and its inbox watcher. Submit the sample before XOVI starts and
   check that conversion leaves no registration intent or error. Activate
   XOVI, then check the original, receipt and EPUB link.
3. Stop Xochitl to take stable hashes of the native book, metadata, content
   and a synthetic `.rm` annotation sentinel. Upgrade by adding the newer
   local APK. Check that the daemon restarted and a repeat drop at root
   reports the original UUID at `My files/Vellum/Harbour/SampleFB2`.
4. Simulate loss of the system unit, enablement and Vellum marker after
   an OS replacement, keeping `/home` intact. Run `vellum reenable` twice.
   Check service readiness, restored mounts and retained data. This does
   not perform a firmware update.
5. Remove, reinstall and explicitly purge. Verify ordinary removal retains
   private files, purge removes the whole tree even with redirected and
   dangling links, and the native hashes never change. Restart Xochitl and
   check the stock web asset and nested listing against the receipt UUID
   over the serial relay. The test sends no taps.

Expected final line: `Vellum smoke test passed; disposable guest stopped.`
The annotation sentinel checks byte preservation. See the separate
[reader test](simulator.md#reading-and-recovery-checks) for real pen input.
`python3 -B scripts/test_sim_vellum.py` checks staging and final listing
validation without a network connection, APK build or running simulator.

### Verified artifacts

The 16 December run used these local development APKs (SHA-256):

- `base.apk` (r0): `290cb644f51be92fa75d332c4041e0ac70b5fb906a0dcbd478dc7f0cc53d1635`
- `upgrade.apk` (test-only r1): `8a4ec30c1401e09939bb1c16de3ee92c2c2a77c1264f6ddcec56de7b1d66619c`

Both revisions rejected the three unsupported targets. The original
receipt, duplicate report and post-purge web listing all identified
`a9fb933e-0bef-4b0b-b13e-4ee3087be7a6` in `Vellum/Harbour`. The EPUB,
metadata, content and annotation sentinel hashes stayed unchanged. Each
run assigns fresh UUIDs, and signing with a different key changes the APK
hashes.

### Release gates

The source archive and development signatures are local test inputs.
Publication still requires a public immutable source URL, an anonymous
clean fetch matching the recipe checksums, and review of the
[redistribution requirements](redistribution.md). The simulator test does
not publish an APK, validate a physical tablet or establish cloud sync safety.

## Stable package index

The [aarch64 index](https://packages.vellum.delivery/aarch64/APKINDEX.tar.gz)
had SHA-256 `fc77e330b89744b7a782ddfcb5d7cdcb6f35a489f3bfb354e748540e7e2dde9a`.
The feed changes; inspect the actual entries, not just the latest recipe:

```sh
curl -fsSL https://packages.vellum.delivery/aarch64/APKINDEX.tar.gz |
  tar -xzOf - APKINDEX |
  awk -v RS='' '/\nP:(librarian|jq|xovi|xovi-extensions|xovi-message-broker|mount-utils)\n/ {print $0 "\n"}'
```

- [Librarian 0.4.0-r0](https://github.com/vellum-dev/vellum/blob/07c1ed30a67bd67d46e8217bffbf339faa708da5/packages/librarian/VELBUILD)
  was the newest entry for 3.27. Both it and 0.3.1-r4 require OS `<3.28`.
  The other entries were 0.4.1-r0 (`>=3.28 <3.29`), 0.4.2-r1 (`>=3.29 <3.30`)
  and [0.4.4-r0](https://github.com/vellum-dev/vellum/blob/ed63966a337ab027eecfa2df768383a2edd83c06/packages/librarian/VELBUILD)
  (`>=3.29 <3.31`). All five require broker `>=18 <20`.
- [xovi-message-broker and xovi-extensions 19.0.1-r1](https://github.com/vellum-dev/vellum/blob/ed63966a337ab027eecfa2df768383a2edd83c06/packages/xovi-extensions/VELBUILD)
  were installed together. The broker depends on the extensions package,
  which requires OS `>=3.20` and XOVI `>=0.3.2-r1`. We used
  [xovi 0.3.3-r3](https://github.com/vellum-dev/vellum/blob/ed63966a337ab027eecfa2df768383a2edd83c06/packages/xovi/VELBUILD).
- [jq 1.8.1-r3](https://github.com/vellum-dev/vellum/blob/ed63966a337ab027eecfa2df768383a2edd83c06/packages/jq/VELBUILD)
  and [mount-utils 1.2.0-r1](https://github.com/vellum-dev/vellum/blob/ed63966a337ab027eecfa2df768383a2edd83c06/packages/mount-utils/VELBUILD)
  completed the set. The installed `xovi.so`, broker, Librarian and jq
  SHA-256 hashes matched the four corresponding [demo files](simulator.md#reproduce).

## What changes on newer firmware?

Upstream source comparisons, **not runtime tests**: [Librarian 0.4.1 for
3.28](https://github.com/rmitchellscott/rm-librarian/compare/v0.4.0...v0.4.1)
replaced `com.remarkable 1.0` with `xofm.libs.library` and switched to QML
calls. [0.4.2 for 3.29](https://github.com/rmitchellscott/rm-librarian/compare/v0.4.1...v0.4.2)
requests entry loading via `DocumentController.library` instead of `Library`.
[0.4.4](https://github.com/rmitchellscott/rm-librarian/compare/v0.4.3...v0.4.4)
moved `createCollection` to `LibraryController`. Recheck both folder creation
and live library visibility before widening the bounds.

The web files **did not change** between 3.27.1.0 and the
[3.29.1.0 Ferrari SWU](https://remarkable-software.s3.us-east-2.amazonaws.com/remarkable-production-image-3.29.1.0-ferrari-public.swu)
(SHA-256 `b94772f860ba8273a35b0dea24d1b74c28b6e8af718f7767c7417687721e2401`).
For the static comparison only, extract each SWU separately with the pinned
[extract_update](https://github.com/katadelos/eink-emulator/blob/a991abe423b6f01eb46abe8b36aa759d77ff5d56/eink_emulator/images/remarkable.py)
(`model="remarkablepp"`, fresh scratch directory) and use the
[read-only debugfs check](simulator.md#usb-drag-and-drop-review-before-hardware).
`webui/index.html` matched (`e2e3251b42e224bcb7415482b6797ac065f9f6fcaac12569145b0b0a3a6df120`),
as did `webui/assets/index.js` (`93b539f7163759a555263636376c045d2823372dd632cc4ff7f725723736a49b`),
with one [import hook](../scripts/sim-web.py) each. Only 3.27.1.0 was booted
and checked against the served JavaScript. Identical assets don't establish
identical Xochitl behavior or justify relaxing the firmware gate.
