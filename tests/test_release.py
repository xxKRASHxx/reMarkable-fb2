"""Exercise release and distribution with in-memory GitHub and disposable files."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import release as r


SHA = "a" * 40
TAG = "1.2.3_alpha1"
SOURCE = b"source archive"
ROOT = Path(__file__).resolve().parents[1]


def recipe(tag):
    return f"""pkgname=remarkable-fb2
pkgver={tag}
pkgrel=0
url="https://github.com/xxKRASHxx/reMarkable-fb2"
source="$url/releases/download/$pkgver/$pkgname-$pkgver.tar.gz"
sha512sums="
{hashlib.sha512(SOURCE).hexdigest()}  remarkable-fb2-{tag}.tar.gz
"
"""


class GitHub:
    """Only the atomic ref POST, draft create, missing uploads and publish may write."""

    def __init__(self, package):
        self.pkg = package
        self.ref = None
        self.release = None
        self.files = {}
        self.writes = []
        self.race = False
        self.corrupt = False

    def __call__(self, command, action, *args):
        tag = self.pkg.tag
        if command == "api":
            if "/git/matching-refs/" in action:
                refs = [{"ref": f"refs/tags/{tag}0", "object": {"type": "tag"}}]
                if self.ref:
                    refs.append({"ref": f"refs/tags/{tag}", "object": self.ref})
                return json.dumps(refs)
            if action.endswith("/git/refs"):
                assert args == ("-X", "POST", "-f", f"ref=refs/tags/{tag}", "-f", f"sha={SHA}")
                self.writes.append("POST")
                self.ref = {"type": "commit", "sha": SHA}
                if self.race:
                    raise subprocess.CalledProcessError(1, "gh")
                return
            if "/releases?" in action:
                return json.dumps([[self.release] if self.release else []])
            if action.endswith("/releases/tags/" + tag):
                return json.dumps(self.release)
            if "/releases/assets/" in action:
                data = self.files[int(action.split("/")[-1])]
                return data + b"!" if self.corrupt else data
            if action.endswith(f"/contents/{r.version.RECIPE}?ref={SHA}"):
                return recipe(tag).encode()
            raise AssertionError(action)

        assert command == "release" and args[0] == tag
        self.writes.append(action)
        if action == "create":
            assert "--verify-tag" in args and "--draft" in args and "--notes-file" in args
            self.release = {
                "id": 1, "tag_name": tag, "name": args[args.index("--title") + 1],
                "target_commitish": args[args.index("--target") + 1], "body": r.NOTES.read_text(),
                "prerelease": "--prerelease" in args, "draft": True, "published_at": None, "assets": [],
            }
        elif action == "edit":
            assert "--draft=false" in args
            self.release.update(draft=False, published_at="2026-12-01")
            return
        else:
            assert action == "upload" and "--clobber" not in args
        for arg in args:
            if Path(arg).parent == r.ASSETS:
                index = max(self.files, default=0) + 1
                self.files[index] = Path(arg).read_bytes()
                self.release["assets"].append({"id": index, "name": Path(arg).name, "state": "uploaded"})


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory(dir="."))
        self.enterContext(contextlib.chdir(work))
        self.enterContext(patch.object(tempfile, "tempdir", str(Path.cwd())))
        self.enterContext(patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "HOME": str(Path.cwd()),
            "GITHUB_RUN_ATTEMPT": "1", "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/main",
            "GITHUB_OUTPUT": "outputs", "GITHUB_STEP_SUMMARY": "summary", "RELEASE_TAG": TAG,
            "GITHUB_SHA": SHA, "SOURCE_COMMIT": SHA,
        }, clear=True))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(r.version, "git", return_value=SHA))
        self.transport = self.enterContext(patch.object(r, "gh"))
        self.pkg = self.stage(TAG)

    def stage(self, tag, signed=True):
        pkg = r.Package(recipe(tag), SHA, signed)
        self.github = GitHub(pkg)
        self.transport.side_effect = self.github
        (r.DIST / "vellum-test").mkdir(parents=True)
        (r.DIST / "aarch64").mkdir()
        for name in pkg.candidate:
            (r.DIST / name).write_bytes(Path(name).name.encode())
        (r.DIST / pkg.source).write_bytes(SOURCE)
        shutil.copyfile(r.DIST / "aarch64" / pkg.apk, r.DIST / "vellum-test/base.apk")
        with (r.DIST / r.RECORD).open("w") as record:
            print("SOURCE_COMMIT=" + SHA, file=record)
            for name in pkg.candidate:
                if name not in (r.RECORD, "vellum-test/base.apk", f"vellum-test/{pkg.key}"):
                    print(f"{r.digest(r.DIST / name)}  {name}", file=record)
        (r.DIST / "not-for-release.rsa").write_bytes(b"unrelated")
        pkg.pack()
        output = dict(line.split("=") for line in Path("outputs").read_text().splitlines())
        self.assertEqual(output["commit"], SHA)
        os.environ["CANDIDATE_SHA256"] = output["sha256"]
        r.CANDIDATE.rename("transfer.tar")
        shutil.rmtree(r.DIST)
        r.DIST.mkdir()
        Path("transfer.tar").rename(r.CANDIDATE)
        pkg.stage()
        r.NOTES.write_text("Release body\n")
        r.version.CHANGELOG.write_text(f"## [Unreleased]\n\n## [{tag}] - 2026-12-01\n\nRelease body\n")
        self.manifest(pkg)
        if signed:
            os.environ["VELLUM_RELEASE_PUBLIC_KEY_SHA256"] = r.digest(r.ASSETS / pkg.key)
        os.environ["MANIFEST_SHA256"] = pkg.verify_local()
        return pkg

    def manifest(self, pkg):
        (r.ASSETS / r.MANIFEST).write_text("".join(
            f"{r.digest(r.ASSETS / name)}  {name}\n" for name in sorted(pkg.assets - {r.MANIFEST})
        ))

    def test_transfer_and_exact_allowlist(self):
        self.assertEqual({p.name for p in r.ASSETS.iterdir()}, self.pkg.assets)
        self.assertNotIn("upgrade.apk", self.pkg.assets)
        self.assertTrue(os.access("dist/fb2d", os.X_OK))
        with tarfile.open(r.CANDIDATE) as archive:
            self.assertNotIn("not-for-release.rsa", archive.getnames())
        with tarfile.open(r.ASSETS / self.pkg.bundle) as bundle:
            self.assertEqual(bundle.getnames(), list(r.BUNDLE))
            self.assertEqual(bundle.getmember("fb2-convert").mode, 0o755)
        os.environ["CANDIDATE_SHA256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "candidate digest"):
            self.pkg.unpack()

    def test_make_manifest_matches_independent_verifier(self):
        Path("scripts").symlink_to(ROOT / "scripts")
        shutil.copyfile(ROOT / "Makefile", "Makefile")
        r.version.RECIPE.parent.mkdir(parents=True)
        r.version.RECIPE.write_text(recipe(TAG))
        (r.ASSETS / r.MANIFEST).unlink()
        subprocess.run(["make", "-s", "release-checksums"], check=True)
        self.pkg.verify_local()

    def test_reject_wrong_key_notes_commit_and_omitted_or_extra_assets(self):
        os.environ["VELLUM_RELEASE_PUBLIC_KEY_SHA256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "identity"):
            r.publish(self.pkg)
        os.environ["VELLUM_RELEASE_PUBLIC_KEY_SHA256"] = r.digest(r.ASSETS / self.pkg.key)
        r.NOTES.write_text("Wrong release")
        with self.assertRaisesRegex(ValueError, "notes"):
            r.publish(self.pkg)
        (r.ASSETS / "upgrade.apk").touch()
        with self.assertRaisesRegex(ValueError, "asset list"):
            r.publish(self.pkg)
        (r.ASSETS / "upgrade.apk").unlink()
        (r.ASSETS / r.MANIFEST).write_text("partial\n")
        with self.assertRaisesRegex(ValueError, "checksums"):
            r.publish(self.pkg)
        (r.ASSETS / r.RECORD).write_text("SOURCE_COMMIT=" + "b" * 40)
        self.manifest(self.pkg)
        with self.assertRaisesRegex(ValueError, "commit"):
            r.publish(self.pkg)
        self.transport.assert_not_called()

    def test_dry_run_uses_disposable_public_key_and_cannot_publish(self):
        shutil.rmtree(r.DIST)
        os.environ["GITHUB_EVENT_NAME"] = "workflow_dispatch"
        pkg = self.stage(TAG, signed=False)
        self.assertIn("vellum-dev.rsa.pub", pkg.assets)
        with self.assertRaisesRegex(ValueError, "push"):
            r.publish(pkg)
        self.transport.assert_not_called()

    def test_publish_exact_tag_prereleases_and_stable(self):
        for suffix in ("_alpha1", "_beta", "_pre", "_rc2", ""):
            with self.subTest(suffix=suffix):
                shutil.rmtree(r.DIST)
                pkg = self.stage("1.2.3" + suffix)
                r.publish(pkg)
                self.assertEqual(self.github.writes, ["POST", "create", "edit"])
                self.assertEqual(self.github.release["prerelease"], bool(suffix))

    def test_atomic_tag_race_stops_before_draft(self):
        self.github.race = True
        with self.assertRaises(subprocess.CalledProcessError):
            r.publish(self.pkg)
        self.assertEqual(self.github.writes, ["POST"])

    def test_lookup_error_is_not_an_available_tag(self):
        with patch.object(r, "tag_commit", side_effect=subprocess.CalledProcessError(1, "gh")):
            with self.assertRaises(subprocess.CalledProcessError):
                r.publish(self.pkg)
        self.assertFalse(self.github.writes)

    def test_tag_only_retry_uploads_once_and_wrong_draft_cannot_resume(self):
        os.environ["GITHUB_RUN_ATTEMPT"] = "2"
        self.github.ref = {"type": "commit", "sha": SHA}
        r.publish(self.pkg)
        self.assertEqual(self.github.writes, ["create", "edit"])
        self.github.writes.clear()
        self.github.release.update(draft=True, target_commitish="b" * 40)
        with self.assertRaisesRegex(ValueError, "metadata"):
            r.publish(self.pkg)
        self.assertFalse(self.github.writes)

    def test_existing_lightweight_annotated_or_moved_tag_blocks_writes(self):
        for attempt, kind, sha in (("1", "commit", SHA), ("2", "tag", SHA), ("2", "commit", "b" * 40)):
            os.environ["GITHUB_RUN_ATTEMPT"] = attempt
            self.github.ref = {"type": kind, "sha": sha}
            with self.assertRaises(ValueError):
                r.publish(self.pkg)
        self.assertFalse(self.github.writes)

    def test_corrupt_draft_stops_before_publication_then_resume_missing_only(self):
        self.github.corrupt = True
        with self.assertRaisesRegex(ValueError, "wrong upload"):
            r.publish(self.pkg)
        self.assertEqual(self.github.writes, ["POST", "create"])
        os.environ["GITHUB_RUN_ATTEMPT"] = "2"
        self.github.corrupt = False
        self.github.release["assets"].pop()
        r.publish(self.pkg)
        self.assertEqual(self.github.writes, ["POST", "create", "upload", "edit"])
        self.github.writes.clear()
        r.publish(self.pkg)
        self.github.corrupt = True
        with self.assertRaisesRegex(ValueError, "wrong upload"):
            r.publish(self.pkg)
        self.assertFalse(self.github.writes)

    def test_select_anonymous_source_and_human_only_handoff(self):
        r.publish(self.pkg)
        self.github.writes.clear()
        shutil.rmtree(r.DIST)
        r.DIST.mkdir()
        with patch.object(r, "upstream_pr", return_value=None), patch("sys.argv", ["release", "select"]):
            r.main()
        with patch.object(r.urllib.request, "urlopen", return_value=io.BytesIO(SOURCE)) as fetch:
            r.check_source(TAG)
            fetch.assert_called_once_with(
                f"https://github.com/xxKRASHxx/reMarkable-fb2/releases/download/{TAG}/{self.pkg.source}",
                timeout=60,
            )
        with patch.object(r.urllib.request, "urlopen", return_value=io.BytesIO(b"login")):
            with self.assertRaisesRegex(ValueError, "SHA-512"):
                r.check_source(TAG)

        Path("upstream/packages").mkdir(parents=True)
        calls = []

        def upstream(args, **kwargs):
            calls.append(args)
            if args[0] == "git":
                return subprocess.CompletedProcess(args, 1, b"diff")
            self.assertFalse(Path(kwargs["env"]["XDG_CACHE_HOME"]).exists())
            if args[0] == "./scripts/build-package.sh":
                apk = Path("upstream/dist/aarch64") / self.pkg.apk
                apk.parent.mkdir(parents=True)
                apk.write_bytes(b"upstream test build only")

        with patch.object(subprocess, "run", side_effect=upstream):
            r.handoff(TAG)
        self.assertEqual(calls[0], ["./scripts/lint-packages.sh", "remarkable-fb2", "--apkbuild-lint"])
        self.assertEqual(calls[1], ["./scripts/build-package.sh", "remarkable-fb2", "aarch64"])
        self.assertEqual((r.HANDOFF / r.PACKAGE).read_text(), recipe(TAG))
        self.assertIn("gh pr create --web", Path("summary").read_text())
        self.assertFalse(self.github.writes)
        self.assertFalse(list(r.HANDOFF.rglob("*.apk")))

    def test_distribution_rejects_private_draft_moved_ref_and_modified_upload(self):
        r.publish(self.pkg)
        self.github.writes.clear()
        shutil.rmtree(r.DIST)
        r.DIST.mkdir()
        self.github.release["draft"] = True
        with self.assertRaisesRegex(ValueError, "published"):
            r.select(TAG)
        self.github.release["draft"] = False
        with patch.object(r, "tag_commit", return_value=None), self.assertRaisesRegex(ValueError, "tag"):
            r.select(TAG)
        with patch.object(r, "tag_commit", side_effect=[SHA, "b" * 40]):
            with self.assertRaisesRegex(ValueError, "tag moved"):
                r.select(TAG)
        shutil.rmtree(r.ASSETS)
        with patch(f"{__name__}.recipe", return_value=recipe("1.2.3_alpha10")):
            with self.assertRaisesRegex(ValueError, "VELBUILD"):
                r.select(TAG)
        self.github.corrupt = True
        with self.assertRaisesRegex(ValueError, "checksums"):
            r.select(TAG)
        self.assertFalse(self.github.writes)

    def test_existing_upstream_pr_is_found_by_exact_recipe_path(self):
        with patch.object(r, "pages", side_effect=[
            [{"number": 1, "html_url": "other"}, {"number": 2, "html_url": "review"}],
            [{"filename": str(r.PACKAGE) + ".bak"}], [{"filename": str(r.PACKAGE)}],
        ]):
            self.assertEqual(r.upstream_pr(), "review")
