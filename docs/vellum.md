# Vellum packages on Paper Pro

On 16 December 2026 a disposable **Paper Pro (Ferrari), 3.27.1.0** passed
the [signed APK lifecycle test](#lifecycle-checks). The packaged `fb2d`
started automatically after reboot. Once we reactivated XOVI, it registered
the queued drive book exactly once. Both the inbox and drive EPUBs kept
their original UUIDs and folders through upgrade, two re-enables, removal,
reinstall and purge.

The [recipe](../src/packages/remarkable-fb2/VELBUILD) requires `rmpp` and
`remarkable-os>=3.27.1.0 remarkable-os<3.27.1.1`. Only the exact four-part
firmware version we tested falls in that range. Vellum [detects the board](https://github.com/vellum-dev/vellum-cli/blob/v0.3.3/src/device/detect.rs)
and [generates virtual packages](https://github.com/vellum-dev/vellum-cli/blob/v0.3.3/src/apk/package.rs).
Paper Pro Move (`Chiappa`, `rmppmove`, also provides `rmppm`) doesn't provide
`rmpp`. Neither do reMarkable 1, 2 or Paper Pure. ARM64 alone isn't enough.
The passing result applies only to this simulator, model and firmware build.

## Removal and purge

`vellum del remarkable-fb2` removes the service and package files but
keeps the private importer directory for a later reinstall. The underlying
apk tool prints `Purging remarkable-fb2` even for ordinary removal. Only
`vellum purge` sets `VELLUM_PURGE=1` for the removal hook.

**Back up the entire private directory before `vellum purge remarkable-fb2`.**
Purge deletes `/home/root/.local/share/remarkable-fb2`, including original
FB2 files, receipts, unfinished jobs, submissions and rejected files. It
removes links in the private directory without deleting their targets.
Native books and annotations stay in Xochitl's separate library. Without
the receipts, importing the same bytes again can create a duplicate.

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
make package-test
```

`make package-test` builds the signed APKs with `make package-artifacts`,
then runs `make package-test-existing`. This prepares the firmware base with
`scripts/simulator.sh prepare` and runs `python3 -B -m scripts.sim.smoke_vellum`.
To repeat the guest checks on the same signed APKs, run
`make package-test-existing`. Keep the whole candidate together, including
`dist/vellum-test/`, `dist/package-build.txt`, the APK under
`dist/aarch64/`, its public key and checksums. If verification fails, check
for files from a different build before [reproducing the failure](simulator.md#reproduce-a-failed-integration-check).
Only the test directory needs `upgrade.apk`. Never copy a private signing
key to the emulator.

Setup builds the pinned [emulator](https://github.com/katadelos/eink-emulator/tree/a991abe423b6f01eb46abe8b36aa759d77ff5d56)
and prepares the [3.27.1.0 Ferrari SWU](https://remarkable-software.s3.us-east-2.amazonaws.com/remarkable-production-image-3.27.1.0-ferrari-public.swu)
(SHA-256 `2a140a2200c0b770f5e152f32bd8184ca45dab1cc9bae08f0e9d2e9c782d82e3`).
The guest boots twice from one temporary disk made from the firmware base
with a fresh home. The test discards that disk on exit. It doesn't open a
saved machine or use `make dist` or `native-assets`. The only book staged
from the host is the bundled `SampleFB2.fb2`, checked by hash.

The [test](../scripts/sim/smoke_vellum.py) needs network access on the host.
It downloads the complete signed index, selected APKs, [Vellum CLI and
bootstrap v0.3.3](https://github.com/vellum-dev/vellum-cli/releases/tag/v0.3.3),
[apk-tools v3.0.7](https://github.com/vellum-dev/apk-tools/releases/tag/v3.0.7)
and the [repository public key](https://github.com/vellum-dev/vellum/blob/ed63966a337ab027eecfa2df768383a2edd83c06/keys/packages.rsa.pub).

The [guest](../scripts/sim/guest/vellum-guest.sh) runs the offline bootstrap.
Expect an empty-cache warning before the guest switches to its local copy of
the stable feed. Vellum detects `reMarkable Ferrari`, generates `rmpp-1.0.0-r0`
and `remarkable-os-3.27.1.0-r0` (provides `/bin/sh`), then verifies and
installs the six signed dependencies below.

### Lifecycle checks

1. Check the SHA-256s of both APKs and the public key on both boots.
   `vellum add` must reject the base APK as untrusted. After adding only
   the candidate's public key, verify both APKs. In a scratch copy of the
   installed package database, apk must accept the real target and reject
   `rmppmove`, 3.27.0.9 and 3.27.1.1 for the expected dependency conflicts.
   These are solver checks, not boots of other models or firmware.
2. Install the candidate. Verify APK ownership and bytes of both binaries, the
   registrar, folder helper, service and OS hook. Compare the unit copied
   into `/etc` to the packaged unit. Require the enabled inbox watcher,
   its exact executable and arguments, no drop-ins and no demo helpers.
3. With web access disabled, submit the sample to `Vellum/Harbour` via
   the inbox. Require a converted EPUB with no registration intent or
   error. Activate XOVI manually and check the receipt, original and EPUB
   link. Stop Xochitl and `fb2d` and write a synthetic `.rm` sentinel.
4. Remount a guest tmpfs read-only. Run the installed `fb2d --import-drive`
   on it with the watcher stopped to release its lock. `Import/Renamed.fb2`
   must resolve to the sample's existing UUID. A distinct book derived
   from the sample at `Import/Offline/Fiction/DriveBook.fb2` must convert
   and stay queued. Compare both sources and unmount before reboot. This
   tests already mounted storage, not USB hardware, discovery or hotplug.
5. Save hashes outside the importer tree and request `systemctl reboot`.
   Wait for a fresh kernel and root prompt on the same serial connection.
   Before reactivating XOVI, confirm that the Linux boot ID changed and
   the packaged watcher started automatically. Check the sample, sentinel
   and queued job. After activation, require exactly one new `usb-drive` receipt
   and the queued EPUB in `Offline/Fiction`. A separate job with an
   uncertain `registering` marker must remain untouched.
6. Upgrade to the next revision built for this test only. Confirm that the
   service started again, then resubmit both originals at root and check
   that their UUIDs and paths haven't changed.
   Simulate loss of the system unit, enablement and Vellum marker after
   an OS replacement, keeping `/home` intact. Run `vellum reenable` twice.
   Check service readiness, restored mounts and retained data. This does
   not perform a firmware update.
7. Remove, reinstall and explicitly purge. Ordinary removal must keep
   private files. Purge must remove the whole importer tree without
   following redirected or dangling links. At each checkpoint verify
   native UUIDs, types, folder chains, EPUB hashes and sentinel bytes.
   Xochitl can rewrite timestamps on startup. Compare identity fields
   across reboot and hash `.metadata` and `.content` byte-for-byte while
   Xochitl is stopped for the drive scan and later package operations.
   Only after purge, enable web access and verify the stock JavaScript
   digest and both exact listings against the receipt UUIDs over the
   serial relay. The test sends no taps.

Expected final line: `Vellum smoke test passed; disposable guest stopped.`
The annotation sentinel checks byte preservation. See the separate
[reader test](simulator.md#reading-and-recovery-checks) for real pen input.
`make test-host` checks staging, reboot evidence,
fallback rejection and listing validation without a network connection,
APK build or running simulator.

### Verified artifacts

The 16 December run used `remarkable-fb2` 0.1.0_alpha, built with vbuild
0.0.39 and abuild 3.16.0-r0. The host and guest agreed on these SHA-256s:

- `base.apk` (r0): `290cb644f51be92fa75d332c4041e0ac70b5fb906a0dcbd478dc7f0cc53d1635`
- `upgrade.apk` (test-only r1): `8a4ec30c1401e09939bb1c16de3ee92c2c2a77c1264f6ddcec56de7b1d66619c`
- `vellum-dev.rsa.pub`: `447722980f047224c7daffca25577ee3d6448504467c04238261b916a737c6dc`

Both revisions rejected all three unsupported targets. In the final
`make package-test` run, Linux boot ID `59243839-091a-4ad2-b7dd-76f80e8aa442`
changed to `278d38a5-7a6d-4254-a687-3ce49fa46bdd` on the same disk. The
r0 watcher ran as PID 867 before shutdown and started automatically as
PID 447 before the second XOVI activation.

The receipts, r1 duplicate reports and post-purge stock listings agreed
on exactly two books. Each EPUB matched its pre-registration SHA-256:

- `Vellum/Harbour/SampleFB2` (inbox, `local`):
  `721814c5-4209-489a-b529-28032e58c1d0`,
  `cc562ea99d83c04d85918dc2ad0303ffdc31ab1d8a0f86a81e4be7d0ae042567`.
- `Offline/Fiction/DriveBook` (`usb-drive`):
  `2be0f928-67b3-4da8-8639-f1b6c930ab13`,
  `a0618f030b5becdf9b01d4970849c15bced677e2594ba93735a895590902177e`.

The sample's `.rm` sentinel kept SHA-256
`5f63135d0f7e3a159cc324b96b644104301329b5913ba40955f0119a55bee1ab`
through purge. These are observations from one run. UUIDs and generated
EPUB hashes can differ on a fresh run. A different signing key also
changes the APK hashes.

## Submit to Vellum

The [GitHub release automation](https://github.com/xxKRASHxx/reMarkable-fb2/issues/6)
and [Vellum submission](https://github.com/xxKRASHxx/reMarkable-fb2/issues/9)
are separate. Repository members can download a [private release](releasing.md#after-squash-merge),
but Vellum can't fetch its source. **Submission is blocked while the project
and source archive are private.** Don't change visibility, put a token in
the URL or substitute a checkout archive. The project owner must first
approve public access and review the [redistribution requirements](redistribution.md).

### Check the selected release

The maintainer chooses an existing published tag. For example, once
`0.1.0_beta` exists, [verify the release](releasing.md#verify-a-release)
and inspect the tagged recipe. From this project, with the tag fetched:

```sh
tag=0.1.0_beta
git show "refs/tags/$tag:src/packages/remarkable-fb2/VELBUILD"
file="remarkable-fb2-$tag.tar.gz"
url="https://github.com/xxKRASHxx/reMarkable-fb2/releases/download/$tag/$file"
work=$(mktemp -d) || exit 1
curl -q -fL "$url" -o "$work/$file" && shasum -a 512 "$work/$file"
```

Confirm the expanded `source` URL matches exactly, `pkgver` is the tag and
the hash matches `sha512sums`. A 404, a login page or a different digest
blocks submission even if `gh release download` works when signed in.

Get the owner's approval to test on a backed-up, unpaired Paper Pro running
3.27.1.0. Agree on rollback before installing anything. Have the tester
verify the signed candidate on that device and record the model, firmware,
version, signing key fingerprint and results of the [import and reboot
checks](#test-the-upstream-package). Keep sync unchanged. Neither a passing
simulator test nor a synthetic ink file can replace a hardware test.

### Prepare the recipe

After hardware sign-off, the maintainer runs
[Distribute: Publish to Vellum](../.github/workflows/publish.yml) from
`main`, specifying the tag explicitly:

```sh
gh workflow run publish.yml --ref main -f tag=0.1.0_beta
gh run list --workflow publish.yml --event workflow_dispatch
```

Open the matching run and check its input. The workflow reads the recipe
at `refs/tags/0.1.0_beta`, even if `main` now has a newer version. It
checks the published assets and recorded commit, repeats the anonymous
download and stages `packages/remarkable-fb2/VELBUILD` in a clean upstream
checkout. Upstream lint and an empty-cache aarch64 build must succeed
without the local URL workaround. This build doesn't replace the GitHub APK.

If a tag moved or a checksum differs, stop and investigate the
[release](releasing.md#recover-or-roll-back). For a temporary download
failure, fix access and dispatch the same tag again. A recipe correction
needs a new release. In the `vellum-handoff-…` artifact, check
`validation.md`, `packages/remarkable-fb2/VELBUILD` and `recipe.diff`.
If the report links to an open PR, follow up there instead of opening another.
The workflow doesn't commit, submit a PR or comment.

### Open the PR yourself

Read [Vellum's contribution rules](https://github.com/vellum-dev/vellum#contributing).
Compare the extracted recipe with the tagged copy and the supplied diff.
In a fresh clone of your personal `vellum` fork, use `origin` for your fork
and `upstream` for `vellum-dev/vellum`. Set `recipe` to the absolute path
of the reviewed `VELBUILD` and `owner` to your GitHub login:

```sh
git fetch upstream main
branch=remarkable-fb2-0.1.0_beta
git switch -c "$branch" upstream/main
mkdir -p packages/remarkable-fb2
cp "$recipe" packages/remarkable-fb2/VELBUILD
git add packages/remarkable-fb2/VELBUILD
git diff --cached --check
git diff --cached
```

Stop if the patch differs from the reviewed change. Compare
`git rev-parse upstream/main` with the commit in `validation.md`. If it
changed, rerun Distribute and review the new diff. Author the commit,
then open the form:

```sh
git commit
git push -u origin "$branch"
gh pr create --web --repo vellum-dev/vellum --base main --head "$owner:$branch"
```

Write and submit the description yourself. Include the source release,
firmware restriction, package checks, device results and the difference
between ordinary removal and purge. Keep simulator and hardware results
separate. Don't attach private books, disks or signing material.

### Test the upstream package

On the approved device, record the current repositories and installed
versions (`vellum info -v`). Once upstream supplies a testing build, follow
the PR's instructions to enable its testing feed and install that exact
revision. Check the version with `vellum info -v` and the service with
`systemctl status fb2d`. Installing an APK from a local file doesn't test
the feed.

1. Submit a throwaway FB2 to a nested folder using the [inbox](simulator.md#inbox-and-job-state).
   Check the queue before [activating XOVI](#activating-registration).
   Open the converted EPUB, add a pen mark and check the original and receipt.
2. Reboot, check that `fb2d` starts, reactivate XOVI and submit the same bytes
   again. Confirm one UUID, the same folder, reading position and annotation.
   Check ordinary removal and reinstall with the private library intact.
3. Report the exact testing revision and results on the PR. Only after the
   required tests pass, post `/ready-for-review`. If a test fails, report the
   failure and withhold that comment.

Follow the upstream instructions to disable the testing feed even if a
test failed. Verify the original feed configuration and run `vellum update`.

Once upstream publishes to stable, remove the test build with
`vellum del remarkable-fb2`. Install from stable with `vellum add remarkable-fb2`
without a file path. If the device still can't fetch the stable package
after you remove the test build, leave it uninstalled until the device
can fetch it. Once installed, compare `vellum info -v` with the stable
index and repeat the import and restart checks. Never [purge](#removal-and-purge) to roll back.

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
with one [import hook](../scripts/sim/web.py) each. Only 3.27.1.0 was booted
and checked against the served JavaScript. Identical assets don't establish
identical Xochitl behavior or justify relaxing the firmware gate.
