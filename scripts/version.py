"""Prepare and verify release metadata from the literal VELBUILD pkgver."""

import argparse
from dataclasses import dataclass
from datetime import date
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tomllib


RECIPE = Path("src/packages/remarkable-fb2/VELBUILD")
CHANGELOG = Path("CHANGELOG.MD")
WORKSPACE = Path("Cargo.toml")
MEMBERS = ("fb2-convert", "fb2d")
PROJECT_URL = "https://github.com/xxKRASHxx/reMarkable-fb2"
SOURCE = '"$url/releases/download/$pkgver/$pkgname-$pkgver.tar.gz"'
FIRST_RELEASE = "0.1.0_alpha"
NUMBER = r"(?:0|[1-9][0-9]{0,19})"
VERSION = re.compile(
    rf"({NUMBER})\.({NUMBER})\.({NUMBER})(?:_(alpha|beta|pre|rc)({NUMBER})?)?"
)
SUMS = re.compile(r'^sha512sums="\n([a-f0-9]{128}  remarkable-fb2-[0-9a-z._]+\.tar\.gz)\n"$', re.M)


@dataclass(frozen=True)
class Version:
    literal: str
    semver: str
    order: tuple


def parse_version(value):
    match = VERSION.fullmatch(value)
    if not match:
        raise ValueError(f"unsupported pkgver: {value!r}")
    major, minor, patch, stage, number = match.groups()
    # For this canonical subset APK compares numeric components, then suffix
    # type, then suffix number (a missing number precedes zero).
    rank = ("alpha", "beta", "pre", "rc", None).index(stage)
    order = (int(major), int(minor), int(patch), rank, int(number or "-1"))
    if max(order) >= 2**64:
        raise ValueError(f"pkgver component out of range: {value!r}")
    semver = f"{major}.{minor}.{patch}"
    if stage:
        semver += f"-{stage}" + (f".{number}" if number else "")
    return Version(value, semver, order)


def assignment(recipe, name):
    """Only accept a single standalone assignment. Never source a PR recipe."""
    if len(re.findall(rf"\b{name}\s*\+?=", recipe)) == 1:
        match = re.search(rf"^{name}=(.*)$", recipe, re.M)
        if match:
            return match[1]
    raise ValueError(f"expected one literal {name}= assignment in VELBUILD")


def read_recipe(recipe):
    version = parse_version(assignment(recipe, "pkgver"))
    if assignment(recipe, "url") != f'"{PROJECT_URL}"':
        raise ValueError(f'expected url="{PROJECT_URL}" in VELBUILD')
    if assignment(recipe, "pkgname") != "remarkable-fb2" or assignment(recipe, "source") != SOURCE:
        raise ValueError(f"expected remarkable-fb2 source={SOURCE} in VELBUILD")
    revision = assignment(recipe, "pkgrel")
    if not re.fullmatch(NUMBER, revision) or int(revision) >= 2**64:
        raise ValueError("invalid pkgrel in VELBUILD")
    checksum = SUMS.search(recipe)
    if assignment(recipe, "sha512sums") != '"' or not checksum:
        raise ValueError("expected one SHA-512 and source filename in VELBUILD")
    return version, revision, checksum[1]


@dataclass(frozen=True)
class Release:
    version: Version
    day: str
    notes: str

    def markdown(self):
        return f"## [{self.version.literal}] - {self.day}\n\n{self.notes}\n"


def parse_changelog(text):
    sections = re.split(r"^( *##(?:[ \t].*)?)$", text, flags=re.M)
    if len(sections) < 3 or sections[1] != "## [Unreleased]":
        raise ValueError(f"{CHANGELOG} must start with ## [Unreleased] after the title")
    releases = []
    for heading, notes in zip(sections[3::2], sections[4::2]):
        match = re.fullmatch(r"## \[([^]]+)\] - ([0-9]{4}-[0-9]{2}-[0-9]{2})", heading)
        if not match:
            raise ValueError(f"invalid or duplicate changelog heading: {heading}")
        date.fromisoformat(match[2])
        releases.append(Release(parse_version(match[1]), match[2], notes.strip("\n")))
    return sections[0], sections[2].strip("\n"), releases


def validate_changelog(text, version):
    _, pending, releases = parse_changelog(text)
    if pending.strip() or not releases or releases[0].version != version:
        raise ValueError(f"run make release-prep for {version.literal} in {CHANGELOG}")
    for release in releases:
        if not re.sub(r"<!--.*?-->", "", release.notes, flags=re.S).strip():
            raise ValueError(f"empty release notes for {release.version.literal}")
    for newer, older in zip(releases, releases[1:]):
        if newer.version.order <= older.version.order:
            raise ValueError("duplicate or out-of-order changelog releases")
    return releases


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def base_releases(base):
    previous = parse_version(assignment(git("show", f"{base}:{RECIPE}"), "pkgver"))
    if git("ls-tree", "--name-only", base, "--", str(CHANGELOG)):
        return previous, validate_changelog(git("show", f"{base}:{CHANGELOG}"), previous)
    if previous.literal != FIRST_RELEASE:
        raise ValueError(f"missing {CHANGELOG} at {base}")
    return previous, []


def prepare_changelog(text, version):
    prefix, pending, releases = parse_changelog(text)
    if not releases and not pending.strip():
        raise ValueError(f"add release notes under [Unreleased] in {CHANGELOG}")
    if releases and releases[0].version == version and not pending.strip():
        return text
    if pending.strip() and (not releases or releases[0].version != version):
        release = Release(version, date.today().isoformat(), pending)
    else:
        # Only relabel an unmerged section. After a competing PR, keep its
        # section below ours when resolving the conflict, even for equal tags.
        _, history = base_releases("origin/main")
        if releases[1:] != history or releases[0] in history:
            raise ValueError(
                "choose a new pkgver and add notes under [Unreleased], or keep just "
                "your prepared section above the complete origin/main history"
            )
        current = releases.pop(0)
        notes = current.notes + "\n\n" + pending if pending.strip() else current.notes
        release = Release(version, current.day, notes)
    history = "\n".join(item.markdown() for item in [release, *releases])
    return prefix + "## [Unreleased]\n\n" + history


def check_base(base, version, revision, releases):
    previous, history = base_releases(base)
    # Only the pre-automation alpha has a recipe but no release history.
    if version.order < previous.order or (version == previous and history):
        raise ValueError(f"pkgver must be newer than {previous.literal} at {base}")
    if version != previous and revision != "0":
        raise ValueError("reset pkgrel to 0 when bumping pkgver")
    if releases[1:] != history:
        raise ValueError(f"{CHANGELOG} must add exactly one release to {base}")


def check_tag(version, allow_tag_at):
    if allow_tag_at and git("rev-parse", "HEAD").strip() != allow_tag_at:
        raise ValueError("--allow-tag-at must be the checked-out commit")
    ref = f"refs/tags/{version.literal}"
    result = subprocess.run(
        ["git", "ls-remote", "--exit-code", "--refs", "--tags", "origin", ref],
        text=True, stdout=subprocess.PIPE,
    )
    if result.returncode == 2 and not result.stdout:
        return
    if result.returncode == 0:
        if allow_tag_at and result.stdout == f"{allow_tag_at}\t{ref}\n":
            return
        raise ValueError(f"tag {version.literal} already exists on origin; choose a new pkgver")
    raise ValueError(f"could not check {ref} on origin (git exit {result.returncode})")


def check_cargo(version):
    if tomllib.loads(WORKSPACE.read_text())["workspace"]["package"]["version"] != version.semver:
        raise ValueError(f"stale workspace version; expected {version.semver}")
    packages = tomllib.loads(Path("Cargo.lock").read_text())["package"]
    for name in MEMBERS:
        manifest = Path("src", name, "Cargo.toml")
        package = tomllib.loads(manifest.read_text())["package"]
        inherited = package["version"]
        if package["name"] != name or not isinstance(inherited, dict) or inherited.get("workspace") is not True:
            raise ValueError(f"{manifest} must inherit version.workspace = true")
        locked = [p["version"] for p in packages if p["name"] == name and "source" not in p]
        if locked != [version.semver]:
            raise ValueError(f"stale Cargo.lock; expected {name} {version.semver}")


def prepare_cargo(version):
    manifest = WORKSPACE.read_text()
    old = tomllib.loads(manifest)["workspace"]["package"]["version"]
    if not Path("Cargo.lock").is_file():
        raise ValueError("restore Cargo.lock before preparing a release")
    if old != version.semver:
        updated, count = re.subn(
            rf'(^\[workspace\.package\]\n(?:[^\[\n].*\n)*?version *= *)"{re.escape(old)}"',
            rf'\g<1>"{version.semver}"', manifest, flags=re.M,
        )
        if count != 1:
            raise ValueError("expected a version in [workspace.package] in Cargo.toml")
        WORKSPACE.write_text(updated)
    # Resolve against the existing lockfile. `cargo update` would also
    # upgrade unrelated dependencies and `--no-deps` would skip the lock.
    subprocess.run(
        ["scripts/dev.sh", "cargo", "metadata", "--format-version=1",
         "--filter-platform", "aarch64-unknown-linux-musl"],
        check=True, stdout=subprocess.DEVNULL,
    )
    return old != version.semver


def archive_checksum(version):
    subprocess.run(["make", "source-archive", "FORCE=1"], check=True)
    archive = Path("dist", f"remarkable-fb2-{version.literal}.tar.gz")
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha512").hexdigest()
    return f"{digest}  {archive.name}"


def prepare(recipe, version, checksum):
    original = CHANGELOG.read_text()
    text = prepare_changelog(original, version)
    validate_changelog(text, version)
    bumped = prepare_cargo(version)
    check_cargo(version)
    updated = recipe.replace(checksum, archive_checksum(version))
    if bumped or not checksum.endswith(f"remarkable-fb2-{version.literal}.tar.gz"):
        updated = re.sub(r"^pkgrel=.*$", "pkgrel=0", updated, flags=re.M)
    if original != text:
        CHANGELOG.write_text(text)
    if updated != recipe:
        RECIPE.write_text(updated)


def run(args):
    recipe = RECIPE.read_text()
    if args.command == "show":
        print(parse_version(assignment(recipe, "pkgver")).literal)
        return
    version, revision, checksum = read_recipe(recipe)
    if args.command == "prepare":
        prepare(recipe, version, checksum)
        return
    releases = validate_changelog(CHANGELOG.read_text(), version)
    if args.command == "notes":
        print(releases[0].notes)
        return
    check_cargo(version)
    if args.base:
        check_base(args.base, version, revision, releases)
        check_tag(version, args.allow_tag_at)
    if archive_checksum(version) != checksum:
        raise ValueError("stale VELBUILD SHA-512 or filename; review sources and run make release-prep")


def commit(value):
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise argparse.ArgumentTypeError("expected a full commit SHA")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show", help="print pkgver")
    commands.add_parser("notes", help="print the release notes for pkgver")
    commands.add_parser("prepare", help="refresh Cargo, release notes and source checksum")
    check = commands.add_parser("check", allow_abbrev=False, help="verify metadata and source checksum")
    check.add_argument("--base", type=commit, help="also compare with this commit and check origin")
    check.add_argument("--allow-tag-at", type=commit, help="publisher retry at this exact commit")
    args = parser.parse_args()
    if args.command == "check" and args.allow_tag_at and not args.base:
        parser.error("--allow-tag-at requires --base")
    try:
        run(args)
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"version: {error}")


if __name__ == "__main__":
    main()
