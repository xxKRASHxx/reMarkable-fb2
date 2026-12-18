# Releasing remarkable-fb2

Every squash merge to `main` authorizes a GitHub Release, even if the PR
only changes documentation. The contributor prepares the version and notes
in the PR. GitHub tests the merged commit again before publishing.

A maintainer decides separately [whether to submit that tag to Vellum](vellum.md#submit-to-vellum).
Vellum can't fetch the source while this repository is private.

## Before the first merge

Maintainers: check these settings in GitHub before enabling publication.
The workflow files don't configure repository rules.

1. Allow squash merges only. Protect `main` against force pushes and
   deletion. Require a PR whose branch is up to date with `main`.
   Once a ready PR reports `Test / Verify merge requirements`, require
   the check named `Verify merge requirements` (job `merge-gate`). Replace
   the old `Test: Verify merge requirements` rule if present. The draft
   summary doesn't count.
2. Allow only the publisher to create tags matching `[0-9]*`. Block
   updates and deletion. Confirm the publisher can create a tag without
   letting contributors bypass the rules. Only the Release publish job
   requests `contents: write`. Don't rely on automatic publication until
   the repository rules enforce these restrictions.
3. Restrict the `release` environment to `main`. Set its secret
   `VELLUM_RELEASE_KEY` to the approved, unencrypted RSA private key in PEM format.
   Set the repository Actions variable `VELLUM_RELEASE_PUBLIC_KEY_SHA256`
   to the lowercase SHA-256 of the corresponding public key file, including
   its final newline (`shasum -a 256 vellum-release.rsa.pub`). Keep an independent
   record of this fingerprint. Only [Release's signing job](../.github/workflows/release.yml)
   on a `main` push writes the PEM to a temporary `VELLUM_RELEASE_KEY_FILE`.
   It removes the file on exit. Keep the key out of the checkout, PRs,
   guests and artifacts. The merge approves publication. Don't require
   another click to publish or a separate environment review.
4. Use clean Ubuntu 24.04 x64 runners with Docker Engine, Compose, Buildx,
   Git, Python 3.11+, Node, `gh`, `curl`, `jq` and a C toolchain. Allow
   downloads of images, firmware, GitHub assets and the Vellum feed. Build
   checks for at least 10 GiB free before integration and installs the QEMU
   dependencies listed in the [simulator action](../.github/actions/simulate/action.yml).
   Allow space for Docker separately.
   Run `make docker-info` locally. On Apple Silicon, [Colima](../README.md#development)
   supplies the Docker VM. Linux uses the existing engine. Both use the
   pinned `linux/amd64` package builder for `aarch64-unknown-linux-musl`.
   Rust runs in Docker. Full-system QEMU runs on the host.

### Rehearse without publishing

Use a prepared candidate branch. In Actions, select
[Release](../.github/workflows/release.yml),
then **Run workflow** on that branch. To use the CLI instead, set `branch`
to the branch name and run:

```sh
gh workflow run release.yml --ref "$branch"
gh run list --workflow release.yml --event workflow_dispatch
```

GitHub requires the dispatch workflow on the default branch. If this is the
PR introducing it, rehearse in an approved isolated repository with that
workflow already on its default branch. Don't push to production `main`
to simulate a dry run.

Check that the run used the intended commit. A manual run validates the
local metadata, signs with a disposable key and runs both integration tests.
Download the `release-aarch64-…` artifact. Compare `release-notes.md` to the
changelog and run `shasum -a 256 -c SHA256SUMS` inside its `release/` directory.
Expect `Release / Publish the GitHub Release` to be skipped. For an unused
beta, run the [exact tag lookup](#when-a-check-fails) before and after
dispatch. Both lookups should exit with status 2. Confirm there is no
draft or published beta in Releases. This rehearsal
doesn't check the protected key, reserve the tag or run Distribute.

## While the PR is a draft

Suppose `main` has shipped `0.1.0_alpha`. In a clean checkout with `origin`
pointing to the base repository, start your branch from current `main`.
Write the user-visible change under `## [Unreleased]` in
[CHANGELOG.MD](../CHANGELOG.MD). For example, a docs PR could say:
“The simulator guide now shows how to repeat the web import check without
opening a saved disk.”

[Test](../.github/workflows/test.yml) runs when you open or reopen a PR,
push a commit or change the PR's draft status. Each run cancels the previous
one for that PR. To repeat the draft checks, run these from the repository root:

```sh
make help
make test
make test-host
make test-node
```

Expect separate Rust, Python and Node results and `Test / Summarize draft tests`.
The firmware download, package build and guest boots wait for a ready PR
with a valid version. You can revise the notes while the change is in draft.

## Prepare the beta

Before marking the PR ready, set `pkgver=0.1.0_beta` in
[VELBUILD](../src/packages/remarkable-fb2/VELBUILD). This is the only
version you choose. `pkgrel` is the APK revision. A new version starts at
`pkgrel=0`; `-r0` belongs in the APK filename only. The first automated
release may keep the untagged `0.1.0_alpha` when the base has no changelog.
After that, each PR must add one newer version and one nonempty section.

```sh
git fetch origin main
git merge-base --is-ancestor origin/main HEAD && make release-prep
git diff -- CHANGELOG.MD Cargo.toml Cargo.lock src/packages/remarkable-fb2/VELBUILD
python3 -B scripts/version.py notes
```

If the ancestry check fails, [update the branch](#when-a-check-fails)
first. `make release-prep` takes no version argument. Review these changes:

- The first section, `## [Unreleased]`, is empty again. Your notes now
  appear under `## [0.1.0_beta] - YYYY-MM-DD` with today's date. Earlier
  releases are unchanged. A second run preserves the date and doesn't
  add another section.
- The [workspace](../Cargo.toml) and both local entries in [Cargo.lock](../Cargo.lock)
  use `0.1.0-beta`. Both crates inherit that version. Check for unrelated
  dependency changes. A numbered candidate such as `0.1.0_rc1` becomes
  `0.1.0-rc.1` only in Cargo.
- The recipe's SHA-512 is for `remarkable-fb2-0.1.0_beta.tar.gz`.
  The source URL ends in `releases/download/0.1.0_beta/remarkable-fb2-0.1.0_beta.tar.gz`.
  The tag and release name are `0.1.0_beta`, without `v`, a hyphenated
  Cargo version or an APK revision.

Commit the four reviewed files with the change. Leave `dist/` out. Run
the ready checks from a trusted checkout (packaging uses the Docker socket):

```sh
make fmt-check clippy
make test-notices
make version-check BASE="$(git rev-parse origin/main)"
make package-lint
make package-artifacts
make web-test-existing
make package-test-existing
```

Stop on the first failure. `version-check` checks the release metadata
against the full base SHA, looks up the exact remote tag and regenerates
the source archive to verify its checksum.
For local metadata and archive checks alone, use `python3 -B scripts/version.py check`.
That doesn't test the base or the remote.

Push and mark the PR ready. Changing the status starts Test again without
another commit. Once the version and recipe checks pass, Test calls
[Build](../.github/actions/build/action.yml) on the proposed merge. Build compiles
once. Both integration jobs use that candidate: `Test / Verify web imports`
uses the staged binaries, and `Test / Verify the APK lifecycle on Paper Pro`
uses the signed APK and a test-only upgrade. Every required job must pass.
A skipped integration job blocks the merge.

## When a check fails

- **Stale branch or competing PR:** save your notes separately, fetch
  `origin/main` and merge it into your branch. Keep its full changelog
  history intact. If another PR took the beta, move only your unpublished
  notes back under `Unreleased`, remove only your unmerged heading and set
  `pkgver=0.1.0_beta1`. This applies even if the first tag hasn't appeared.
  Run `make release-prep`, review the notes and diff, commit and repeat
  `make version-check BASE="$(git rev-parse origin/main)"`. Push the update.
- **Tag collision or lookup error:** inspect the exact ref, not a local
  tag list or the Releases page:

  ```sh
  git ls-remote --exit-code --refs --tags origin refs/tags/0.1.0_beta
  echo "$?"
  ```

  Exit 0 means the tag exists, lightweight or annotated. Choose a newer
  version as above. Only exit 2 means available. Other results block the
  merge: check `git remote get-url origin`, read access to the private
  repository and connectivity, then retry. Don't delete a tag to free it.
- **Stale checksum:** review the [source allowlist](../scripts/package-source.sh)
  and the changed inputs. Run `make release-prep` again, inspect the new
  SHA-512 and rerun version, notice and package checks. Don't copy a digest
  from a failed job into the recipe.
- **Guest failure:** open the failing job and [repeat that test](simulator.md#reproduce-a-failed-integration-check)
  with matching artifacts. If the guest failed to boot or the test never
  ran, the release hasn't passed. Keep the PR in draft until fixed.

## After squash merge

The maintainer opens **Actions → Release** and selects the push for the
squash commit. Release compares that SHA with `github.event.before`,
rechecks the tag and calls Build on the merged sources. It doesn't reuse
PR artifacts. Build signs with the release key, tests the candidate and
passes the artifact ID, digest and source commit to Release.

Release extracts the matching notes and verifies the [allowed assets](redistribution.md#what-ships)
and checksums. The publisher creates the tag at the merged SHA, uploads
a draft, verifies the uploaded bytes and publishes automatically.
`_alpha`, `_beta`, `_pre` and `_rc` versions are prereleases. Plain
`X.Y.Z` is stable. A newer merge doesn't cancel this release.

### Verify a release

Use a fresh download directory. Compare the remote tag's SHA with the
commit shown in the push run and the downloaded build record:

```sh
tag=0.1.0_beta
git ls-remote --exit-code --refs --tags origin "refs/tags/$tag"
gh release view "$tag" --json tagName,isDraft,isPrerelease,assets,body
out=$(mktemp -d) || exit 1
gh release download "$tag" --dir "$out"
grep '^SOURCE_COMMIT=' "$out/package-build.txt"
(cd "$out" && shasum -a 256 -c SHA256SUMS)
shasum -a 256 "$out/vellum-release.rsa.pub"
```

For the beta, expect `isDraft: false` and `isPrerelease: true`. Match the
notes to the tagged changelog. Expect five `OK` results and exactly the
[six allowed files](redistribution.md#what-ships). Compare the public key's
SHA-256 with the independently recorded fingerprint. Stop on any mismatch.
A checksum downloaded beside a package can't establish who signed it.

With `apk-tools` in a clean environment, trust only the verified key.
For the beta's first APK revision, require exit 0 from:

```sh
keys=$(mktemp -d) || exit 1
cp "$out/vellum-release.rsa.pub" "$keys/"
apk verify --keys-dir "$keys" "$out/remarkable-fb2-$tag-r0.apk"
```

### Recover or roll back

- If an infrastructure failure interrupted a push run, inspect the exact
  tag, SHA, draft and build record first. For a failed upload, rerun the
  failed job of the **original push run** to reuse its verified artifacts.
  A retry for that SHA can add missing files to a matching draft. An
  identical published release needs no change. A manual dispatch is always
  a dry run.
- Stop if someone else created the tag first, the tag points elsewhere,
  the signing identity changed or any published bytes differ. Investigate
  before shipping a correction in a new PR with a higher `pkgver`. Never
  move a tag or replace published assets.
- For a bad release, stop recommending it and hold Vellum submission.
  On an approved device, stop `fb2d`, back up the private library and
  native documents, then use `vellum del remarkable-fb2`. Restore a known
  compatible, verified build only after checking data compatibility.
  [Purge destroys originals and receipts](vellum.md#removal-and-purge).
  Ship the fix or revert as a new version.

[Distribute](../.github/workflows/publish.yml) runs only when a maintainer
selects a published tag on `main`. It produces files for review after the
public-source and upstream build checks. It never submits the PR.
