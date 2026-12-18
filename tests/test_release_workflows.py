"""Guard the event and permission boundaries without a live Actions run."""

from pathlib import Path
import re
import unittest


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
TEST, BUILD, RELEASE, DISTRIBUTE = (
    (WORKFLOWS / f"{name}.yml").read_text() for name in ("test", "build", "release", "publish")
)
MAIN_PUSH = "if: github.event_name == 'push' && github.ref == 'refs/heads/main'"


def job(workflow, name):
    return re.search(rf"^  {name}:\n(.*?)(?=^  \w[\w-]*:|\Z)", workflow, re.M | re.S)[1]


class WorkflowTests(unittest.TestCase):
    def test_same_commit_draft_to_ready_transition(self):
        self.assertIn("ready_for_review, converted_to_draft", TEST)
        self.assertIn("cancel-in-progress: true", TEST)
        gate = job(TEST, "merge-gate")
        self.assertIn("if: always()", gate)
        self.assertIn("draft && 'Summarize draft tests' || 'Verify merge requirements'", gate)
        common = ("rust", "python", "node")
        ready = ("style", "notices", "version", "lint", "build")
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
        integration = job(BUILD, "integration")
        self.assertIn("needs: [package, sign]", integration)
        self.assertIn("target: package-test-existing", integration)
        self.assertIn("target: web-test-existing", integration)
        self.assertIn("make ${{ matrix.target }}", integration)
        verified = job(BUILD, "verified")
        self.assertIn("needs: integration", verified)
        self.assertIn("if: always()", verified)
        self.assertIn('test "${{ needs.integration.result }}" = success', verified)
        self.assertNotIn("continue-on-error", BUILD + RELEASE)
        for workflow in (TEST, RELEASE):
            self.assertIn("uses: ./.github/workflows/build.yml", job(workflow, "build"))
        for name, needs in (("build", "version"), ("prepare", "build"), ("publish", "prepare")):
            self.assertIn("needs: " + needs, job(RELEASE, name))
            self.assertNotIn("always()", job(RELEASE, name))

    def test_only_protected_main_signs_and_only_publisher_writes(self):
        combined = TEST + BUILD + RELEASE + DISTRIBUTE
        self.assertEqual(combined.count("contents: write"), 1)
        self.assertEqual(combined.count("secrets."), 1)
        self.assertNotIn("secrets: inherit", combined)
        sign = job(BUILD, "sign")
        self.assertIn(MAIN_PUSH, sign)
        self.assertIn("environment: release", sign)
        self.assertIn("secrets.VELLUM_RELEASE_KEY", sign)
        self.assertIn("vars.VELLUM_RELEASE_PUBLIC_KEY_SHA256", sign)
        self.assertIn("github.event_name == 'workflow_dispatch'", job(BUILD, "package"))
        self.assertIn(MAIN_PUSH, job(RELEASE, "publish"))
        self.assertIn("contents: write", job(RELEASE, "publish"))
        self.assertIn("cancel-in-progress: false", RELEASE)
        self.assertIn("github.event.before", job(RELEASE, "version"))
        self.assertIn('check --base "$BASE" --allow-tag-at "$GITHUB_SHA"', RELEASE)
        self.assertIn("run: python3 -B scripts/version.py check\n", RELEASE)

    def test_immutable_transfers_and_scoped_checkout_credentials(self):
        for workflow in (TEST, BUILD, RELEASE, DISTRIBUTE):
            self.assertIn("contents: read", workflow)
            for action in re.findall(r"uses: (actions/\S+)", workflow):
                self.assertRegex(action, r"^actions/[\w-]+@[a-f0-9]{40}$")
            for step in re.split(r"^      - ", workflow, flags=re.M):
                if "uses: actions/download-artifact" in step:
                    self.assertIn("artifact-ids: ${{ needs.", step)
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
