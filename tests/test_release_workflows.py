"""Guard the event and permission boundaries without a live Actions run."""

from pathlib import Path
import re
import unittest


GITHUB = Path(__file__).resolve().parents[1] / ".github"
TEST, RELEASE, DISTRIBUTE = (
    (GITHUB / "workflows" / f"{name}.yml").read_text() for name in ("test", "release", "publish")
)
BUILD, SIMULATE = (
    (GITHUB / "actions" / name / "action.yml").read_text() for name in ("build", "simulate")
)
MAIN_PUSH = "if: github.event_name == 'push' && github.ref == 'refs/heads/main'"


def job(workflow, name):
    return re.search(rf"^  {name}:\n(.*?)(?=^  \w[\w-]*:|\Z)", workflow, re.M | re.S)[1]


class WorkflowTests(unittest.TestCase):
    def test_check_names_are_stage_and_action(self):
        for workflow, stage in ((TEST, "Test"), (RELEASE, "Release"), (DISTRIBUTE, "Distribute")):
            self.assertEqual(workflow.splitlines()[0], f"name: {stage}")
            # GitHub inserts the caller job name for nested workflows.
            self.assertNotIn("uses: ./.github/workflows/", workflow)
            for name in re.findall(r"^    name: (.+)$", workflow, re.M):
                self.assertNotRegex(name, r"(Test|Build|Release|Distribute):| / ")
        self.assertIn("name: Run Rust tests", job(TEST, "rust"))
        self.assertIn("name: ${{ matrix.check }}", job(TEST, "integration"))

    def test_same_commit_draft_to_ready_transition(self):
        self.assertIn("ready_for_review, converted_to_draft", TEST)
        self.assertIn("cancel-in-progress: true", TEST)
        gate = job(TEST, "merge-gate")
        self.assertIn("if: always()", gate)
        self.assertIn("draft && 'Summarize draft tests' || 'Verify merge requirements'", gate)
        common = ("rust", "python", "node")
        ready = ("style", "notices", "version", "lint", "build", "integration")
        self.assertIn(f"needs: [{', '.join(common + ready)}]", gate)
        # Check the whole predicate: a skipped or failed build must not act like success.
        def passed(names):
            return " && ".join(f"needs.{name}.result == 'success'" for name in names)

        expected = f"{passed(common)} && (github.event.pull_request.draft || ({passed(ready)}))"
        self.assertIn("${{ " + expected + " }}", " ".join(gate.split()))
        self.assertIn('test "$PASSED" = true', gate)
        for name in common:
            self.assertNotIn("if:", job(TEST, name))
        for name in ("style", "notices", "version"):
            self.assertIn("github.event.pull_request.draft == false", job(TEST, name))
        self.assertIn("needs: version", job(TEST, "lint"))
        self.assertIn("needs: [version, lint]", job(TEST, "build"))
        self.assertIn('git merge-base --is-ancestor "$BASE" "$PR_HEAD"', job(TEST, "version"))
        self.assertEqual(TEST.count("make test-node"), 1)

    def test_failed_simulator_blocks_release(self):
        for workflow in (TEST, RELEASE):
            integration = job(workflow, "integration")
            self.assertIn("target: package-test-existing", integration)
            self.assertIn("target: web-test-existing", integration)
            self.assertIn("uses: ./.github/actions/simulate", integration)
            self.assertIn("target: ${{ matrix.target }}", integration)
        self.assertIn('make "$TARGET"', SIMULATE)
        self.assertIn("needs: build", job(TEST, "integration"))
        self.assertIn("needs: [package, sign]", job(RELEASE, "integration"))
        prepare = job(RELEASE, "prepare")
        self.assertIn("needs: [package, sign, integration]", prepare)
        self.assertIn('test "${{ needs.integration.result }}" = success', prepare)
        self.assertNotIn("continue-on-error", TEST + RELEASE + BUILD + SIMULATE)
        self.assertIn("uses: ./.github/actions/build", job(TEST, "build"))
        for name in ("package", "sign"):
            self.assertIn("uses: ./.github/actions/build", job(RELEASE, name))
        for name, needs in (("package", "version"), ("sign", "version")):
            self.assertIn("needs: " + needs, job(RELEASE, name))
            self.assertNotIn("always()", job(RELEASE, name))

    def test_publish_ignores_only_the_skipped_disposable_build(self):
        publisher = job(RELEASE, "publish")
        self.assertIn("needs: [sign, integration, prepare]", publisher)
        self.assertIn(
            "if: >- ${{ !cancelled() && github.event_name == 'push' && "
            "github.ref == 'refs/heads/main' && needs.sign.result == 'success' && "
            "needs.integration.result == 'success' && needs.prepare.result == 'success' }}",
            " ".join(publisher.split()),
        )

    def test_release_retry_is_scoped_to_a_workflow_only_repair(self):
        version = job(RELEASE, "version")
        self.assertNotIn("Release-Retry", TEST)
        self.assertIn("trailers:key=Release-Retry,valueonly", version)
        self.assertIn('test "$retry" = "$BASE"', version)
        self.assertIn('test "$(git log -1 --format=%P)" = "$BASE"', version)
        self.assertIn('git diff --quiet "$BASE" HEAD -- .', version)
        self.assertEqual(re.findall(r"':\(exclude\)([^']+)'", version),
                         [".github/workflows/release.yml", "tests/test_release_workflows.py"])
        self.assertLess(version.index('BASE=$(git rev-parse "$BASE^1")'),
                        version.index('make version-check BASE="$BASE"'))

    def test_only_protected_main_signs_and_only_publisher_writes(self):
        combined = TEST + BUILD + SIMULATE + RELEASE + DISTRIBUTE
        self.assertEqual(combined.count("contents: write"), 1)
        self.assertEqual(combined.count("secrets."), 1)
        self.assertNotIn("secrets: inherit", combined)
        sign = job(RELEASE, "sign")
        self.assertIn(MAIN_PUSH, sign)
        self.assertIn("environment: release", sign)
        self.assertIn("secrets.VELLUM_RELEASE_KEY", sign)
        self.assertIn("vars.VELLUM_RELEASE_PUBLIC_KEY_SHA256", sign)
        self.assertIn("github.event_name == 'workflow_dispatch'", job(RELEASE, "package"))
        self.assertIn("contents: write", job(RELEASE, "publish"))
        self.assertIn("cancel-in-progress: false", RELEASE)
        self.assertIn("github.event.before", job(RELEASE, "version"))
        self.assertIn('check --base "$BASE" --allow-tag-at "$GITHUB_SHA"', RELEASE)
        self.assertIn("run: python3 -B scripts/version.py check\n", RELEASE)

    def test_immutable_transfers_and_scoped_checkout_credentials(self):
        for workflow in (TEST, RELEASE, DISTRIBUTE):
            self.assertIn("contents: read", workflow)
        for workflow in (TEST, RELEASE, DISTRIBUTE, BUILD, SIMULATE):
            for action in re.findall(r"uses: (actions/\S+)", workflow):
                self.assertRegex(action, r"^actions/[\w-]+@[a-f0-9]{40}$")
            for step in re.split(r"^ {4,6}- ", workflow, flags=re.M):
                if "uses: actions/download-artifact" in step:
                    self.assertIn("artifact-ids: ${{ inputs.artifact-id" if workflow == SIMULATE
                                  else "artifact-ids: ${{ needs.", step)
                    self.assertIn("digest-mismatch: error", step)
                    self.assertNotIn("run-id:", step)
                if "uses: actions/upload-artifact" in step:
                    self.assertIn("if-no-files-found: error", step)
                if "uses: actions/checkout" in step and "persist-credentials: false" not in step:
                    self.assertIn("fetch-depth: 0", step)
                    self.assertIn(step.split("uses: ")[1].split("persist-credentials")[0],
                                  job(workflow, "version"))

    def test_handoff_is_explicitly_selected_and_read_only(self):
        self.assertIn("workflow_dispatch:\n    inputs:\n      tag:", DISTRIBUTE)
        self.assertIn("required: true", DISTRIBUTE)
        self.assertIn("type: string", DISTRIBUTE)
        self.assertIn("pull-requests: read", DISTRIBUTE)
        self.assertIn("if: github.ref == 'refs/heads/main'", DISTRIBUTE)
        self.assertNotIn("workflow_call", DISTRIBUTE)
        self.assertNotIn("publish.yml", RELEASE)
        self.assertEqual(DISTRIBUTE.count("GH_TOKEN:"), 1)
        self.assertLess(DISTRIBUTE.index("release.py select"), DISTRIBUTE.index("release.py source"))
        self.assertLess(DISTRIBUTE.index("release.py source"), DISTRIBUTE.index("release.py handoff"))
