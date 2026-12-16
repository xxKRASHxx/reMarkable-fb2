"""Host-only staging and final listing checks; no packages, network or emulator required."""

import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch


SMOKE = runpy.run_path(str(Path(__file__).with_name("smoke-vellum.py")))
BOOK = "84a4b46f-69cc-4b7e-aacd-bfe3b87bece5"
FOLDER = "dffcf136-7f25-469f-9506-2e91a9bfbdb2"
HARBOUR = "dd933a53-d590-4beb-a0f7-5ebccbfc6dbf"


class Vellum(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.home = self.work / "home"
        self.artifacts = self.work / "artifacts"
        self.artifacts.mkdir()
        for name in ("base.apk", "upgrade.apk", "vellum-dev.rsa"):
            (self.artifacts / name).write_text(name)
        self.public = self.artifacts / "vellum-dev.rsa.pub"
        self.public.write_text("-----BEGIN PUBLIC KEY-----\nVEVTVA==\n-----END PUBLIC KEY-----\n")

    def stage(self):
        stage = SMOKE["stage"]
        with patch.dict(stage.__globals__, fetch=Mock()):
            stage(self.home, self.artifacts)

    def test_stage_only_expected_inputs(self):
        self.stage()
        test = self.home / "root/vellum-test"
        self.assertEqual({p.name for p in test.iterdir()}, {
            ".disposable", "vellum-guest.sh", "base.apk", "upgrade.apk", "vellum-dev.rsa.pub",
            "SampleFB2.fb2", "sample.sha256",
        })
        self.assertEqual((test / "sample.sha256").read_text().strip(), SMOKE["FILES"]["DEMO_SHA"])
        self.assertFalse((self.home / "root/.local").exists())
        self.assertFalse((self.home / "root/.vellum").exists())

    def test_reject_linked_artifact(self):
        self.public.unlink()
        self.public.symlink_to("vellum-dev.rsa")
        with self.assertRaisesRegex(ValueError, "regular test artifact"):
            self.stage()

    def test_reject_non_public_key(self):
        self.public.write_text("wrong key type")
        with self.assertRaisesRegex(ValueError, "public signing key"):
            self.stage()

    def test_require_purge_before_listing(self):
        (self.work / "console.log").write_text(f"Receipt: {BOOK}\n")
        with self.assertRaisesRegex(RuntimeError, "purge"):
            SMOKE["verify"](self.work, Mock())

    def test_listing_must_match_pre_purge_receipt(self):
        (self.work / "console.log").write_text(
            f"Receipt: {BOOK}\nVellum lifecycle passed; native book and annotation unchanged\n")
        relay = Mock()

        def listing(book):
            return [(200, {}, json.dumps([{"ID": uid, "Parent": parent, "VisibleName": name,
                                          "fileType": kind}])) for uid, parent, name, kind in (
                (FOLDER, "", "Vellum", ""), (HARBOUR, FOLDER, "Harbour", ""),
                (book, HARBOUR, "SampleFB2", "epub"))]

        with patch.dict(SMOKE["WEB"], web_overlay=Mock(return_value=True)):
            relay.exchange.side_effect = listing(BOOK)
            SMOKE["verify"](self.work, relay)
            relay.exchange.side_effect = listing("12345678-aaaa-bbbb-cccc-0123456789ab")
            with self.assertRaisesRegex(RuntimeError, "Wrong EPUB"):
                SMOKE["verify"](self.work, relay)


if __name__ == "__main__":
    unittest.main()
