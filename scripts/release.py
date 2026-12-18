"""Stage and verify one Actions candidate; publish only on a main push."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

if __package__:
    from . import version
else:
    import version


DIST = Path("dist")
CANDIDATE = DIST / "candidate.tar"
ASSETS = DIST / "release"
NOTES = DIST / "release-notes.md"
RECORD = "package-build.txt"
MANIFEST = "SHA256SUMS"
PROGRAMS = ("fb2d", "fb2-convert")
BUNDLE = (*PROGRAMS, "LICENSE", "THIRD-PARTY-NOTICES.txt", "COPYRIGHT-library.html")
REPO = "repos/{owner}/{repo}"
UPSTREAM = "vellum-dev/vellum"
PACKAGE = Path("packages/remarkable-fb2/VELBUILD")
HANDOFF = DIST / "handoff"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path, algorithm="sha256"):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def output(**values):
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for key, value in values.items():
            print(f"{key}={value}", file=out)


class Package:
    def __init__(self, recipe, commit, signed):
        self.version, revision, checksum = version.read_recipe(recipe)
        self.tag = self.version.literal
        self.commit = version.commit(commit)
        self.key = "vellum-release.rsa.pub" if signed else "vellum-dev.rsa.pub"
        stem = f"remarkable-fb2-{self.tag}"
        self.source = f"{stem}.tar.gz"
        self.apk = f"{stem}-r{revision}.apk"
        self.bundle = f"{stem}-aarch64.tar.gz"
        self.sha512, filename = checksum.split()
        require(filename == self.source, "wrong VELBUILD source filename")
        self.assets = {self.source, self.apk, self.bundle, self.key, RECORD, MANIFEST}
        self.candidate = (
            self.source, f"aarch64/{self.apk}", self.key, RECORD, *BUNDLE,
            "vellum-test/base.apk", "vellum-test/upgrade.apk", f"vellum-test/{self.key}",
        )

    def verify_record(self, directory):
        lines = (directory / RECORD).read_text().splitlines()
        require([s for s in lines if s.startswith("SOURCE_COMMIT=")] ==
                [f"SOURCE_COMMIT={self.commit}"], "wrong build commit")
        hashes = {}
        for line in lines:
            match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
            if match:
                checksum, name = match.groups()
                require(name not in hashes, f"duplicate build record: {name}")
                hashes[name] = checksum
        expected = {self.source, self.key, f"aarch64/{self.apk}", *BUNDLE, "vellum-test/upgrade.apk"}
        require(hashes.keys() == expected, "unexpected or missing build record files")
        require(digest(directory / self.source, "sha512") == self.sha512, "wrong source SHA-512")
        for name in (self.source, self.key, f"aarch64/{self.apk}"):
            path = directory / (name if directory == DIST else Path(name).name)
            require(digest(path) == hashes[name], f"build record mismatch: {name}")
        if directory == DIST:
            for name in (*BUNDLE, "vellum-test/upgrade.apk"):
                require(digest(DIST / name) == hashes[name], f"build record mismatch: {name}")
            for source, copy in ((f"aarch64/{self.apk}", "base.apk"), (self.key, self.key)):
                require(digest(DIST / source) == digest(DIST / "vellum-test" / copy),
                        f"lifecycle test input mismatch: {copy}")
        return hashes

    def pack(self):
        self.verify_record(DIST)
        with tarfile.open(CANDIDATE, "x", dereference=True) as archive:
            for name in self.candidate:
                path = DIST / name
                require(path.is_file() and not path.is_symlink() and path.stat().st_size,
                        f"invalid candidate file: {name}")
                archive.add(path, name)
        output(sha256=digest(CANDIDATE), commit=self.commit)

    def unpack(self):
        require(digest(CANDIDATE) == os.environ["CANDIDATE_SHA256"], "wrong candidate digest")
        with tarfile.open(CANDIDATE, "r:") as archive:
            require(archive.getnames() == list(self.candidate), "wrong candidate file list")
            for member in archive:
                require(member.isfile() and member.size, f"invalid candidate: {member.name}")
                path = DIST / member.name
                path.parent.mkdir(exist_ok=True)
                with path.open("xb") as dest:
                    shutil.copyfileobj(archive.extractfile(member), dest)
                path.chmod(0o755 if member.name in PROGRAMS else 0o644)
        self.verify_record(DIST)

    def stage(self):
        self.unpack()
        ASSETS.mkdir()
        for name in (self.source, f"aarch64/{self.apk}", self.key, RECORD):
            shutil.copyfile(DIST / name, ASSETS / Path(name).name)
        # Do not leak runner paths, user IDs or timestamps into the binary bundle.
        with gzip.GzipFile(ASSETS / self.bundle, "wb", mtime=0) as gz, \
                tarfile.open(fileobj=gz, mode="w") as archive:
            for name in BUNDLE:
                entry = tarfile.TarInfo(name)
                entry.mode = 0o755 if name in PROGRAMS else 0o644
                entry.size = (DIST / name).stat().st_size
                with (DIST / name).open("rb") as data:
                    archive.addfile(entry, data)

    def verify(self):
        require({p.name for p in ASSETS.iterdir()} == self.assets, "wrong release asset list")
        for path in ASSETS.iterdir():
            require(path.is_file() and not path.is_symlink() and path.stat().st_size,
                    f"invalid release file: {path}")
        expected = [f"{digest(ASSETS / name)}  {name}" for name in self.assets - {MANIFEST}]
        require(sorted((ASSETS / MANIFEST).read_text().splitlines()) == sorted(expected),
                "release checksums do not match the allowlist")
        record = self.verify_record(ASSETS)
        with tarfile.open(ASSETS / self.bundle, "r:gz") as archive:
            require(archive.getnames() == list(BUNDLE), "wrong binary bundle contents")
            for member in archive:
                mode = 0o755 if member.name in PROGRAMS else 0o644
                require(member.isfile() and member.size and member.mode == mode,
                        f"invalid binary bundle entry: {member.name}")
                checksum = hashlib.file_digest(archive.extractfile(member), "sha256").hexdigest()
                require(checksum == record[member.name], f"wrong bundled file: {member.name}")
        return digest(ASSETS / MANIFEST)

    def verify_local(self):
        manifest = self.verify()
        if os.environ["GITHUB_EVENT_NAME"] == "push":
            require(digest(ASSETS / self.key) == os.environ["VELLUM_RELEASE_PUBLIC_KEY_SHA256"],
                    "unexpected signing identity")
        notes = version.validate_changelog(version.CHANGELOG.read_text(), self.version)[0].notes
        require(NOTES.read_text().strip() == notes.strip(), "wrong changelog notes")
        return manifest


def gh(*args):
    return subprocess.check_output(["gh", *args])


def api(endpoint, *args):
    return json.loads(gh("api", endpoint, *args))


def pages(endpoint):
    for page in api(endpoint, "--paginate", "--slurp"):
        yield from page


def tag_commit(tag):
    refs = api(f"{REPO}/git/matching-refs/tags/{tag}")
    for ref in refs:
        if ref["ref"] == f"refs/tags/{tag}":
            require(ref["object"]["type"] == "commit", "expected the publisher's lightweight tag")
            return version.commit(ref["object"]["sha"])
    return None


def release_for(tag):
    # GET releases/tags/:tag omits drafts. Do not treat lookup errors as absence.
    matches = [r for r in pages(f"{REPO}/releases?per_page=100") if r["tag_name"] == tag]
    require(len(matches) <= 1, "ambiguous GitHub release")
    return matches[0] if matches else None


def check_release(package, release):
    require(release and release["tag_name"] == release["name"] == package.tag
            and release["target_commitish"] == package.commit
            and release["prerelease"] == ("_" in package.tag), "release metadata mismatch")
    if NOTES.exists():
        require(release["body"].replace("\r\n", "\n").strip() == NOTES.read_text().strip(),
                "release notes mismatch")
    names = [a["name"] for a in release["assets"]]
    require(len(names) == len(set(names)) and set(names) <= package.assets,
            "unexpected or duplicate GitHub asset")
    for asset in release["assets"]:
        name = asset["name"]
        require(asset["state"] == "uploaded", f"incomplete upload: {name}")
        data = gh("api", f"{REPO}/releases/assets/{int(asset['id'])}",
                  "-H", "Accept: application/octet-stream")
        path = ASSETS / name
        if path.exists():
            require(hashlib.sha256(data).hexdigest() == digest(path), f"wrong upload: {name}")
        else:
            path.write_bytes(data)
    return sorted(package.assets - set(names))


def publish(package):
    require(os.environ["GITHUB_EVENT_NAME"] == "push" and os.environ["GITHUB_REF"] == "refs/heads/main",
            "publication requires a push to main")
    require(package.verify_local() == os.environ["MANIFEST_SHA256"], "wrong manifest digest")
    retry = int(os.environ["GITHUB_RUN_ATTEMPT"]) > 1
    tag = package.tag
    release = release_for(tag)
    current = tag_commit(tag)
    if current is None:
        require(not release, "refusing to restore a deleted release tag")
        print("Release: Create the Git tag", flush=True)
        # No update fallback, even if a concurrent creator picked the same SHA.
        gh("api", f"{REPO}/git/refs", "-X", "POST", "-f", f"ref=refs/tags/{tag}",
           "-f", f"sha={package.commit}")
    else:
        require(retry and current == package.commit, "tag collision: " + tag)
    require(tag_commit(tag) == package.commit, "tag moved before draft")

    print("Release: Upload the draft release", flush=True)
    if not release:
        gh("release", "create", tag, "--verify-tag", "--draft", "--target", package.commit,
           "--title", tag, "--notes-file", str(NOTES), *(["--prerelease"] if "_" in tag else []),
           *(str(ASSETS / name) for name in sorted(package.assets)))
    else:
        missing = check_release(package, release)
        if not release["draft"]:
            require(not missing, "incomplete published release")
            print("Matching release already published.")
            return
        if missing:
            gh("release", "upload", tag, *(str(ASSETS / name) for name in missing))

    print("Release: Verify uploaded checksums", flush=True)
    draft = release_for(tag)
    require(not check_release(package, draft) and draft["draft"], "incomplete or unexpected draft")
    require(not release or release["id"] == draft["id"], "draft changed")
    require(tag_commit(tag) == package.commit, "tag moved during upload")
    print("Release: Publish the GitHub Release", flush=True)
    gh("release", "edit", tag, "--verify-tag", "--draft=false")


def select(tag):
    commit = tag_commit(tag)
    require(commit, "no such tag: " + tag)
    release = api(f"{REPO}/releases/tags/{tag}")
    require(not release["draft"] and release["published_at"], "release is not published")
    recipe = gh("api", f"{REPO}/contents/{version.RECIPE}?ref={commit}",
                "-H", "Accept: application/vnd.github.raw+json")
    package = Package(recipe.decode(), commit, True)
    require(tag == package.tag, "tagged VELBUILD does not match the selected version")
    ASSETS.mkdir()
    require(not check_release(package, release), "missing GitHub assets")
    package.verify()
    require(tag_commit(tag) == commit, "tag moved during verification")
    (DIST / "VELBUILD").write_bytes(recipe)


def check_source(tag):
    recipe = (DIST / "VELBUILD").read_text()
    parsed, _, checksum = version.read_recipe(recipe)
    require(parsed.literal == tag, "unexpected release source")
    filename = f"remarkable-fb2-{tag}.tar.gz"
    with urllib.request.urlopen(f"{version.PROJECT_URL}/releases/download/{tag}/{filename}", timeout=60) as stream:
        actual = hashlib.file_digest(stream, "sha512").hexdigest()
    require(checksum == f"{actual}  {filename}", "anonymous download failed SHA-512 verification")


def upstream_pr():
    for pr in pages(f"repos/{UPSTREAM}/pulls?state=open&per_page=100"):
        files = pages(f"repos/{UPSTREAM}/pulls/{pr['number']}/files?per_page=100")
        if any(item["filename"] == str(PACKAGE) for item in files):
            return pr["html_url"]
    return None


def handoff(tag):
    upstream = Path("upstream")
    target = upstream / PACKAGE
    parsed, revision, _ = version.read_recipe((DIST / "VELBUILD").read_text())
    require(parsed.literal == tag, "handoff recipe does not match selected tag")
    require(not (upstream / "dist").exists(), "upstream build output is not clean")
    target.parent.mkdir(exist_ok=True)
    tracked = target.exists()
    shutil.copyfile(DIST / "VELBUILD", target)
    for script, option in (("lint-packages", "--apkbuild-lint"), ("build-package", "aarch64")):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, HOME=home, XDG_CACHE_HOME=f"{home}/.cache", VBUILD_DRIVER="docker")
            subprocess.run([f"./scripts/{script}.sh", "remarkable-fb2", option], check=True,
                           cwd=upstream, env=env)
    apk = upstream / "dist/aarch64" / f"remarkable-fb2-{tag}-r{revision}.apk"
    require(apk.is_file() and apk.stat().st_size, "upstream skipped the ARM64 build")
    require(target.read_bytes() == (DIST / "VELBUILD").read_bytes(), "recipe changed during validation")
    (HANDOFF / PACKAGE).parent.mkdir(parents=True)
    shutil.copyfile(target, HANDOFF / PACKAGE)
    args = ["git", "diff", "--", str(PACKAGE)] if tracked else [
        "git", "diff", "--no-index", "--", "/dev/null", str(PACKAGE)]
    diff = subprocess.run(args, cwd=upstream, stdout=subprocess.PIPE)
    require(diff.returncode == (0 if tracked else 1) and diff.stdout, "missing recipe diff")
    (HANDOFF / "recipe.diff").write_bytes(diff.stdout)
    base = version.git("-C", "upstream", "rev-parse", "HEAD").strip()
    review = (DIST / "review.txt").read_text()
    report = (f"Verified {tag}: published assets, anonymous source SHA-512, "
              f"upstream lint and empty-cache aarch64 build at {base}.\n\n{review}\n")
    (HANDOFF / "validation.md").write_text(report)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(report, file=summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["candidate", "unpack", "stage", "verify", "publish",
                                           "select", "source", "handoff"])
    action = parser.parse_args().action
    if action in ("select", "source", "handoff"):
        tag = version.parse_version(os.environ["RELEASE_TAG"]).literal
        if action == "select":
            select(tag)
            link = upstream_pr()
            (DIST / "review.txt").write_text(
                f"Review the existing upstream PR: {link}" if link else
                "Review `recipe.diff`, commit the recipe yourself and push to your fork. "
                "Write and submit the PR yourself using "
                "`gh pr create --web --repo vellum-dev/vellum --base main --head <owner>:<branch>`."
            )
        elif action == "source":
            check_source(tag)
        else:
            handoff(tag)
        return

    commit = os.environ["GITHUB_SHA"]
    require(commit == os.environ["SOURCE_COMMIT"] == version.git("rev-parse", "HEAD").strip(),
            "checkout does not match the triggering SHA")
    package = Package(version.RECIPE.read_text(), commit, os.environ["GITHUB_EVENT_NAME"] == "push")
    if action == "candidate":
        package.pack()
    elif action == "unpack":
        package.unpack()
    elif action == "stage":
        package.stage()
    elif action == "verify":
        output(sha256=package.verify_local())
    elif action == "publish":
        publish(package)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, argparse.ArgumentTypeError, OSError, tarfile.TarError,
            subprocess.CalledProcessError) as error:
        sys.exit(f"release: {error}")
