"""Offline release contract tests. No local tags, Docker or network needed."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from datetime import date
import hashlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import version as v


BASE = "1" * 40
HEAD = "2" * 40
ALPHA = "0.1.0_alpha"
BETA = "0.1.0_beta"
HEADER = "# Changelog\n\n## [Unreleased]\n\n"
FIRST = "## [0.1.0_alpha] - 2026-01-01\n\nInitial notes.\n"
NOTES = "### Reader\n\n- Keep **formatting**.  \n  Including this line.\n"
ARCHIVE = b"fresh source tarball"
SHA512 = hashlib.sha512(ARCHIVE).hexdigest()


def recipe(pkgver=ALPHA, revision=0):
    return (
        f"pkgname=remarkable-fb2\npkgver={pkgver}\npkgrel={revision}\n"
        'url="https://github.com/xxKRASHxx/reMarkable-fb2"\n'
        'source="$url/releases/download/$pkgver/$pkgname-$pkgver.tar.gz"\n'
        f'sha512sums="\n{SHA512}  remarkable-fb2-{pkgver}.tar.gz\n"\n'
    )


class VersionTests(unittest.TestCase):
    def test_apk_order_and_cargo_mapping(self):
        examples = [
            ("0.1.0_alpha", "0.1.0-alpha"), ("0.1.0_alpha0", "0.1.0-alpha.0"),
            ("0.1.0_alpha2", "0.1.0-alpha.2"), ("0.1.0_alpha10", "0.1.0-alpha.10"),
            ("0.1.0_beta", "0.1.0-beta"), ("0.1.0_pre", "0.1.0-pre"),
            ("0.1.0_rc1", "0.1.0-rc.1"), ("0.1.0", "0.1.0"),
            ("0.1.1_alpha", "0.1.1-alpha"), ("0.2.0", "0.2.0"),
            ("0.10.0", "0.10.0"), ("1.0.0", "1.0.0"),
        ]
        versions = [v.parse_version(name) for name, _ in examples]
        self.assertEqual([ver.semver for ver in versions], [semver for _, semver in examples])
        for a, b in zip(versions, versions[1:]):
            self.assertLess(a.order, b.order)

    def test_unsupported_versions(self):
        for bad in (
            "v1.0.0", "1.0", "1.0.0.0", "1.0.0-r1", "01.0.0", "1.0.00",
            "1.0.0_alpha01", "1.0.0_rc.1", "1.0.0-dev", "1.0.0_alpha_beta",
            "1.0.0_dev", "1.0.0+abc", "１.２.３", "18446744073709551616.0.0",
            "1.0.0 # comment", '"1.0.0"', "1.0.0\n", "$(echo 1.0.0)", "1.0.0; exit",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                v.parse_version(bad)

    def test_ambiguous_or_stale_recipe(self):
        for bad in (
            recipe() + "pkgver=1.2.3\n", recipe() + "export pkgver=1.2.3\n",
            recipe() + "   pkgrel=7\n", recipe().replace("pkgrel=0", "pkgrel=00"),
            recipe().replace("pkgver=", "export pkgver="),
            recipe().replace("pkgname=remarkable-fb2", "pkgname=other"),
            recipe().replace("xxKRASHxx/reMarkable-fb2", "other/reMarkable-fb2"),
            recipe().replace("download/$pkgver", "download/v0.1.0-alpha"),
            recipe().replace(SHA512, "SKIP"), recipe().replace(SHA512, SHA512 + "  other\n" + SHA512),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                v.read_recipe(bad)

    def test_invalid_or_empty_changelog(self):
        for text in (
            "", FIRST, HEADER, HEADER + HEADER + FIRST, HEADER + FIRST * 2,
            HEADER + "Not released yet\n" + FIRST, HEADER + FIRST.replace(ALPHA, BETA),
            HEADER + FIRST.replace("2026-01-01", "2026-02-29"),
            HEADER + FIRST.replace("Initial notes.", "<!-- TODO -->"),
            HEADER + FIRST.replace("Initial notes.", "  "),
            HEADER + FIRST + FIRST.replace(ALPHA, BETA),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                v.validate_changelog(text, v.parse_version(ALPHA))

    def test_prepare_needs_real_notes_and_retains_existing_date(self):
        version = v.parse_version(ALPHA)
        with self.assertRaisesRegex(ValueError, "add release notes"):
            v.prepare_changelog(HEADER, version)
        with patch.object(v, "base_releases", return_value=(version, [])):
            updated = v.prepare_changelog(HEADER + NOTES + "\n" + FIRST, version)
        self.assertEqual(updated, HEADER + FIRST + "\n" + NOTES)
        self.assertEqual(v.prepare_changelog(updated, version), updated)

    def test_stale_pr_keeps_its_date_and_competing_release(self):
        winner = "## [0.1.0_beta] - 2026-03-04\n\nOther PR.\n\n" + FIRST
        local = "## [0.1.0_beta] - 2026-03-03\n\n" + NOTES + "\n"
        version = v.parse_version("0.1.0_beta1")
        history = v.validate_changelog(HEADER + winner, v.parse_version(BETA))
        with patch.object(v, "base_releases", return_value=(v.parse_version(BETA), history)):
            result = v.prepare_changelog(HEADER + local + winner, version)
            self.assertEqual(result, HEADER + local.replace(BETA, version.literal) + winner)
            self.assertEqual(v.prepare_changelog(result, version), result)
            v.check_base(BASE, version, "0", v.validate_changelog(result, version))
            for missing in (winner, local + FIRST):
                with self.assertRaisesRegex(ValueError, "origin/main"):
                    v.prepare_changelog(HEADER + missing, version)

    def test_base_requires_one_new_section_and_newer_pkgver_even_without_a_tag(self):
        alpha, beta = map(v.parse_version, (ALPHA, BETA))
        history = v.validate_changelog(HEADER + FIRST, alpha)
        candidate = v.Release(beta, "2026-03-01", "New notes")
        with patch.object(v, "base_releases", return_value=(alpha, history)):
            v.check_base(BASE, beta, "0", [candidate, *history])
            for older in (alpha, v.parse_version("0.0.9")):
                with self.assertRaisesRegex(ValueError, "newer"):
                    v.check_base(BASE, older, "1", history)
            with self.assertRaisesRegex(ValueError, "pkgrel"):
                v.check_base(BASE, beta, "1", [candidate, *history])
            for altered in ([candidate], [candidate, candidate, *history],
                            [candidate, v.Release(alpha, "2026-01-01", "Other notes")]):
                with self.assertRaisesRegex(ValueError, "exactly one"):
                    v.check_base(BASE, beta, "0", altered)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        v.RECIPE.parent.mkdir(parents=True)
        v.RECIPE.write_text(recipe())
        v.CHANGELOG.write_text(HEADER + FIRST)
        v.WORKSPACE.write_text('[workspace.package]\nversion = "0.1.0-alpha"\n')
        self.lock = Path("Cargo.lock")
        self.lock.write_text("".join(
            f'[[package]]\nname = "{name}"\nversion = "0.1.0-alpha"\n' for name in v.MEMBERS
        ) + '[[package]]\nname = "other"\nversion = "1.0.2"\n')
        for name in v.MEMBERS:
            manifest = Path("src", name, "Cargo.toml")
            manifest.parent.mkdir()
            manifest.write_text(f'[package]\nname = "{name}"\nversion.workspace = true\n')
        Path("dist").mkdir()
        self.git = self.enterContext(patch.object(v, "git"))
        self.process = self.enterContext(patch.object(subprocess, "run", side_effect=self.dispatch))
        self.remote = subprocess.CompletedProcess([], 2, stdout="")

    def dispatch(self, command, **kwargs):
        if command[:3] == ["scripts/dev.sh", "cargo", "metadata"]:
            self.assertNotIn("--no-deps", command)
            self.assertNotIn("--locked", command)
            target = v.read_recipe(v.RECIPE.read_text())[0].semver
            self.assertIn(f'version = "{target}"', v.WORKSPACE.read_text())
            self.lock.write_text(self.lock.read_text().replace("0.1.0-alpha", target))
        elif command == ["make", "source-archive", "FORCE=1"]:
            version = v.read_recipe(v.RECIPE.read_text())[0]
            v.check_cargo(version)
            Path(f"dist/remarkable-fb2-{version.literal}.tar.gz").write_bytes(ARCHIVE)
        elif command[:2] == ["git", "ls-remote"]:
            return self.remote
        else:
            self.fail(f"unexpected command: {command}")

    def cli(self, *args):
        with patch("sys.argv", ["version.py", *args]), redirect_stdout(io.StringIO()) as output:
            v.main()
        return output.getvalue()

    def test_print_only_literal_version_and_notes_without_sourcing(self):
        v.RECIPE.write_text(recipe() + "touch executed\n")
        self.assertEqual(self.cli("show"), ALPHA + "\n")
        self.assertEqual(self.cli("notes"), "Initial notes.\n")
        v.RECIPE.write_text(recipe("$(touch executed)"))
        with self.assertRaisesRegex(SystemExit, "unsupported"):
            self.cli("show")
        self.assertFalse(Path("executed").exists())
        self.process.assert_not_called()

    def test_prepare_bump_and_repeat(self):
        old = recipe(revision=3).replace("pkgver=" + ALPHA, "pkgver=" + BETA)
        v.RECIPE.write_text(old.replace(SHA512, "a" * 128))
        v.CHANGELOG.write_text(HEADER + NOTES + "\n" + FIRST)
        self.cli("prepare")
        self.assertEqual(v.RECIPE.read_text(), recipe(BETA))
        self.assertEqual(v.CHANGELOG.read_text(),
                         HEADER + f"## [{BETA}] - {date.today()}\n\n" + NOTES + "\n" + FIRST)
        self.assertEqual(self.cli("notes"), NOTES)
        self.assertIn('version = "1.0.2"', self.lock.read_text())
        files = [v.RECIPE, v.CHANGELOG, v.WORKSPACE, self.lock]
        before = [file.read_bytes() for file in files]
        self.cli("prepare")
        self.cli("check")
        self.assertEqual(before, [file.read_bytes() for file in files])
        self.git.assert_not_called()

    def test_failed_archive_does_not_consume_notes_or_update_checksum(self):
        old = recipe(revision=3).replace("pkgver=" + ALPHA, "pkgver=" + BETA)
        v.RECIPE.write_text(old)
        original = HEADER + NOTES + "\n" + FIRST
        v.CHANGELOG.write_text(original)
        with patch.object(v, "archive_checksum", side_effect=subprocess.CalledProcessError(2, "make")):
            with self.assertRaisesRegex(SystemExit, "make"):
                self.cli("prepare")
        self.assertEqual(v.RECIPE.read_text(), old)
        self.assertEqual(v.CHANGELOG.read_text(), original)
        self.cli("prepare")
        self.assertEqual(v.RECIPE.read_text(), recipe(BETA))
        self.assertEqual(self.cli("notes"), NOTES)

    def test_local_check_does_not_contact_origin_or_trust_cached_source(self):
        v.RECIPE.write_text(recipe().replace(SHA512, "f" * 128))
        Path(f"dist/remarkable-fb2-{ALPHA}.tar.gz").write_bytes(b"old")
        with self.assertRaisesRegex(SystemExit, "stale VELBUILD"):
            self.cli("check")
        self.process.assert_called_once_with(["make", "source-archive", "FORCE=1"], check=True)
        self.git.assert_not_called()
        self.cli("prepare")
        self.assertEqual(v.RECIPE.read_text(), recipe())
        self.assertEqual(v.CHANGELOG.read_text(), HEADER + FIRST)
        v.RECIPE.write_text(recipe().replace(ALPHA + ".tar.gz", BETA + ".tar.gz"))
        with self.assertRaisesRegex(SystemExit, "filename"):
            self.cli("check")

    def test_stale_cargo_metadata_rejected_before_archive(self):
        for file, original, stale in (
            (v.WORKSPACE, "0.1.0-alpha", "1.0.0"), (self.lock, "0.1.0-alpha", "1.0.0"),
            (Path("src/fb2d/Cargo.toml"), "version.workspace = true", 'version = "0.1.0-alpha"'),
        ):
            with self.subTest(file=file):
                text = file.read_text()
                file.write_text(text.replace(original, stale))
                with self.assertRaisesRegex(SystemExit, "stale|inherit"):
                    self.cli("check")
                file.write_text(text)
        self.process.assert_not_called()

    def test_initial_alpha_requires_successful_exact_remote_lookup(self):
        self.git.side_effect = [recipe(), ""]
        self.cli("check", "--base", BASE)
        self.assertEqual(self.process.call_args_list[0].args[0],
                         ["git", "ls-remote", "--exit-code", "--refs", "--tags", "origin",
                          "refs/tags/" + ALPHA])
        self.git.side_effect = [recipe(), "CHANGELOG.MD", HEADER + FIRST]
        with self.assertRaisesRegex(SystemExit, "newer"):
            self.cli("check", "--base", BASE)
        self.git.side_effect = [recipe(BETA), ""]
        with self.assertRaisesRegex(SystemExit, "missing CHANGELOG"):
            self.cli("check", "--base", BASE)

    def test_annotated_lightweight_and_lookup_failures_block(self):
        for status, output, error in (
            (0, HEAD + "\trefs/tags/" + ALPHA + "\n", "already exists"),
            (0, "a" * 40 + "\trefs/tags/" + ALPHA + "\n", "already exists"),
            (128, "", "could not check"), (1, "", "could not check"),
            (2, "unexpected", "could not check"),
        ):
            with self.subTest(status=status, output=output):
                self.git.side_effect = [recipe(), ""]
                self.remote = subprocess.CompletedProcess([], status, stdout=output)
                with self.assertRaisesRegex(SystemExit, error):
                    self.cli("check", "--base", BASE)

    def test_retry_accepts_only_exact_ref_and_checked_out_commit(self):
        ref = "refs/tags/" + ALPHA
        self.remote = subprocess.CompletedProcess([], 0, stdout=f"{HEAD}\t{ref}\n")
        self.git.side_effect = [recipe(), "", HEAD]
        self.cli("check", "--base", BASE, "--allow-tag-at", HEAD)
        for commit, output in ((BASE, f"{HEAD}\t{ref}\n"), (HEAD, f"{BASE}\t{ref}\n"),
                               (HEAD, f"{HEAD}\t{ref}10\n"), (HEAD, "")):
            self.git.side_effect = [recipe(), "", commit]
            self.remote = subprocess.CompletedProcess([], 0, stdout=output)
            with self.assertRaisesRegex(SystemExit, "already exists|checked-out"):
                self.cli("check", "--base", BASE, "--allow-tag-at", HEAD)

    def test_numbered_prerelease_lookup_uses_an_exact_ref(self):
        alpha1 = v.parse_version("0.1.0_alpha1")
        v.check_tag(alpha1, None)
        self.assertEqual(self.process.call_args.args[0][-1], "refs/tags/0.1.0_alpha1")
        self.git.return_value = HEAD
        self.remote = subprocess.CompletedProcess([], 0, stdout=f"{HEAD}\trefs/tags/0.1.0_alpha10\n")
        with self.assertRaisesRegex(ValueError, "already exists"):
            v.check_tag(alpha1, HEAD)

    def test_bad_arguments_do_not_start_any_work(self):
        for args in (("check", "--allow-tag-at", HEAD), ("check", "--base", "main"),
                     ("prepare", BETA), ("check", "--base", BASE, "--allow-tag-at", "HEAD")):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.cli(*args)
        self.git.assert_not_called()
        self.process.assert_not_called()


if __name__ == "__main__":
    unittest.main()
