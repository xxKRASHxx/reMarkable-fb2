"""Check packaging entry points with disposable files, without Docker or keys."""

import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

from scripts import release, version


ROOT = Path(__file__).resolve().parents[1]


class Packaging(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        (self.root / "scripts").mkdir()
        for name in ("Makefile", "scripts/version.py", "scripts/release.py", "scripts/package-source.sh",
                     "scripts/package-checksums.sh", "scripts/package-sign.sh"):
            (self.root / name).symlink_to(ROOT / name)
        self.commit = version.git("rev-parse", "HEAD").strip()
        recipe = (ROOT / version.RECIPE).read_text()
        _, _, checksum = version.read_recipe(recipe)
        self.source = b"fixture"
        recipe = recipe.replace(checksum.split()[0], hashlib.sha512(self.source).hexdigest())
        path = self.root / version.RECIPE
        path.parent.mkdir(parents=True)
        path.write_text(recipe)
        self.pkg = release.Package(recipe, self.commit, signed=False)

    def command(self, *args, success=True, **env):
        result = subprocess.run(args, cwd=self.root, capture_output=True, text=True,
                                env={"PATH": os.environ["PATH"], "HOME": str(self.root),
                                     "SOURCE_COMMIT": self.commit, **env})
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_empty_checkout_keeps_dist_separate_from_package_build(self):
        for target in ("package", "package-artifacts"):
            result = self.command("make", "-n", "-o", "runtime", target)
            self.assertNotIn("overriding", result.stderr)
            self.assertNotIn("exec dev", result.stdout)
            self.assertIn("scripts/package-sign.sh check", result.stdout)
        result = self.command("make", "-n", "-o", "runtime", "dist")
        self.assertIn("exec dev cp", result.stdout)

    def test_release_manifest_uses_staged_assets_only_and_rechecks_existing_bytes(self):
        directory = self.root / release.ASSETS
        directory.mkdir(parents=True)
        names = self.pkg.assets - {release.MANIFEST}
        for name in names:
            (directory / name).write_text(name)
        self.command("make", "release-checksums")
        manifest = directory / release.MANIFEST
        self.assertCountEqual(manifest.read_text().splitlines(),
                              [f"{release.digest(directory / name)}  {name}" for name in names])
        self.command("make", "release-checksums")
        extra = directory / "upgrade.apk"
        extra.write_bytes(b"not for publication")
        self.command("make", "release-checksums", success=False)
        extra.unlink()
        manifest.write_text("modified\n")
        self.command("make", "release-checksums", success=False)

    def write_candidate(self):
        dist = self.root / release.DIST
        for name in self.pkg.candidate:
            path = dist / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(path.name)
        (dist / self.pkg.source).write_bytes(self.source)
        (dist / "vellum-test/base.apk").write_text(self.pkg.apk)
        with (dist / release.RECORD).open("w") as record:
            print(f"SOURCE_COMMIT={self.commit}", file=record)
            for name in self.pkg.candidate:
                if name not in (release.RECORD, "vellum-test/base.apk", f"vellum-test/{self.pkg.key}"):
                    print(f"{release.digest(dist / name)}  {name}", file=record)
        return dist

    def test_dry_run_transfers_only_the_candidate_and_verifies_the_staged_manifest(self):
        dist = self.write_candidate()
        (dist / "example.rsa").write_text("unrelated fixture")
        (self.root / version.CHANGELOG).write_text(
            f"## [Unreleased]\n\n## [{self.pkg.tag}] - 2026-12-17\n\nFixture notes.\n"
        )
        env = dict(GITHUB_SHA=self.commit, GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_OUTPUT="outputs")
        cli = ("python3", "-B", "scripts/release.py")
        self.command(*cli, "candidate", **env)
        outputs = (self.root / "outputs").read_text().splitlines()
        self.assertEqual(outputs, [f"sha256={release.digest(self.root / release.CANDIDATE)}",
                                   f"commit={self.commit}"])
        env["CANDIDATE_SHA256"] = outputs[0].split("=")[1]
        with tarfile.open(self.root / release.CANDIDATE) as archive:
            self.assertEqual(archive.getnames(), list(self.pkg.candidate))
        # Release gets only the transferred tar, not the packaging job's dist/.
        built = dist.rename(self.root / "built")
        dist.mkdir()
        (built / release.CANDIDATE.name).rename(self.root / release.CANDIDATE)
        notes = self.command("python3", "-B", "scripts/version.py", "notes")
        (self.root / release.NOTES).write_text(notes.stdout)
        self.command(*cli, "stage", **env)
        self.command("make", "verify-candidate")
        assets = self.root / release.ASSETS
        for _ in range(2):
            self.command("make", "release-checksums")
            self.command(*cli, "verify", **env)
        self.assertEqual({path.name for path in assets.iterdir()}, self.pkg.assets)
        manifest = release.digest(assets / release.MANIFEST)
        self.assertEqual((self.root / "outputs").read_text().splitlines()[2:], [f"sha256={manifest}"] * 2)

    def test_reject_ambiguous_candidate_before_transfer_or_testing(self):
        record = self.write_candidate() / release.RECORD
        original = record.read_text()
        for name in ("fb2d", "vellum-release.rsa.pub", "aarch64/other-r0.apk"):
            record.write_text(original + f"{'0' * 64}  {name}\n")
            self.command("make", "verify-candidate", success=False)
            self.command("python3", "-B", "scripts/release.py", "candidate", success=False,
                         GITHUB_SHA=self.commit, GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_OUTPUT="outputs")
            self.assertFalse((self.root / release.CANDIDATE).exists())

    def test_existing_tests_reject_mismatches_before_guest_setup(self):
        dist = self.write_candidate()
        self.command("make", "verify-candidate")
        for target, name in (("web-test-existing", "fb2d"), ("package-test-existing", "vellum-test/upgrade.apk")):
            path = dist / name
            path.write_bytes(b"modified")
            result = self.command("make", target, success=False)
            self.assertIn(name, result.stderr)
            self.assertNotIn("simulator.sh prepare", result.stdout)
            path.write_text(path.name)

    def test_no_fallback_to_dev_key_for_release_requests(self):
        check = ("bash", "scripts/package-sign.sh", "check")
        self.command(*check)
        fingerprint = {"VELLUM_RELEASE_PUBLIC_KEY_SHA256": "0" * 64}
        self.command(*check, success=False, GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/main")
        self.command(*check, success=False, **fingerprint)
        self.command(*check, success=False, VELLUM_RELEASE_KEY_FILE="")
        self.command(*check, success=False, VELLUM_RELEASE_KEY_FILE=str(self.root / version.RECIPE),
                     **fingerprint)
