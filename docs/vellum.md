# Paper Pro dependency check

On 16 December 2026 a disposable **Paper Pro (Ferrari), 3.27.1.0** installed
Librarian 0.4.0 and its dependencies from the stable Vellum index. Xochitl
listed the converted EPUB in the requested subfolder with the UUID returned
through the registrar. No firmware change is needed for
[the compatibility check](https://github.com/xxKRASHxx/reMarkable-fb2/issues/1).

The [recipe](../src/packages/remarkable-fb2/VELBUILD) requires `rmpp` and
`remarkable-os>=3.27.1.0 remarkable-os<3.27.1.1`. This covers just the tested
four-part firmware build. Vellum [detects the board](https://github.com/vellum-dev/vellum-cli/blob/v0.3.3/src/device/detect.rs)
and [generates virtual packages](https://github.com/vellum-dev/vellum-cli/blob/v0.3.3/src/apk/package.rs).
Paper Pro Move (`Chiappa`, `rmppmove`, also provides `rmppm`) doesn't provide
`rmpp`. Neither do reMarkable 1, 2 or Paper Pure. ARM64 alone is insufficient.
No physical device, other firmware build or other model passed this test.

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

Prepare the Paper Pro firmware base as in [simulator setup](simulator.md#reproduce).
Use the pinned [emulator](https://github.com/katadelos/eink-emulator/tree/a991abe423b6f01eb46abe8b36aa759d77ff5d56)
and [3.27.1.0 Ferrari SWU](https://remarkable-software.s3.us-east-2.amazonaws.com/remarkable-production-image-3.27.1.0-ferrari-public.swu)
(SHA-256 `2a140a2200c0b770f5e152f32bd8184ca45dab1cc9bae08f0e9d2e9c782d82e3`).
With `gh` and `curl` on the host, run from the repository root:

```sh
make dist
python3 -B scripts/smoke-vellum.py
```

The [test](../scripts/smoke-vellum.py) needs network access on the host.
It downloads the complete signed index, selected APKs, [Vellum CLI and
bootstrap v0.3.3](https://github.com/vellum-dev/vellum-cli/releases/tag/v0.3.3),
[apk-tools v3.0.7](https://github.com/vellum-dev/apk-tools/releases/tag/v3.0.7)
and the [repository public key](https://github.com/vellum-dev/vellum/blob/ed63966a337ab027eecfa2df768383a2edd83c06/keys/packages.rsa.pub).
It builds a fresh home on a temporary disk from the firmware base, never the
saved disk. It doesn't use `native-assets`.

The [guest](../scripts/vellum-guest.sh) runs the offline bootstrap. An initial
empty-cache warning is expected before it switches to the local copy of the
stable feed. Vellum detects `reMarkable Ferrari`, generates `rmpp-1.0.0-r0`
and `remarkable-os-3.27.1.0-r0` (provides `/bin/sh`), then installs all six
requested versions in one transaction. The test checks `vellum info -v` and
simulates the local recipe's `depends` with apk. The development image runs
`package()` to stage the install tree. The guest copies that tree into
`/home/root/.vellum` and starts the unmodified service from `/run/systemd/system`.
This tests the packaged files, not APK creation or installation hooks.

The guest delivers `SampleFB2.fb2` before XOVI starts and checks that
conversion leaves no registration intent or error. After activating XOVI,
it checks the original, receipt and EPUB link, restarts `fb2d` and submits
the same bytes at root. Only after the duplicate check does it enable the
stock web interface to verify the nested listing after an Xochitl restart.
The test sends no taps.

Expected: `Vellum smoke test passed; disposable guest stopped.` Each run gets
new IDs. In one run, the receipt for `SampleFB2.fb2` and the stock
`/documents/<parent>` listing both identified `84a4b46f-69cc-4b7e-aacd-bfe3b87bece5`
as an EPUB. Its `Parent` was `dd933a53-d590-4beb-a0f7-5ebccbfc6dbf` (Harbour)
under `dffcf136-7f25-469f-9506-2e91a9bfbdb2` (Vellum) at root. The
[adapter](../scripts/native-register.sh) calls `ensureFolder:Vellum/Harbour`
and `importDocument:<absolute path>,<Harbour UUID>` via the broker. It checks
the returned UUID, unique matching bytes, metadata, type and parent before
`fb2d` can publish the receipt.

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
