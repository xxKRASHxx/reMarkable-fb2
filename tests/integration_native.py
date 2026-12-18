"""Exercise the real ARM64 artifacts on an isolated ext4 scratch image."""

import json
import os
import shutil
import subprocess
from unittest.mock import patch

from scripts.sim import files
from test_sim_native import BOOK, Scratch


class NativeAssets(Scratch):
    def test_stopped_disk_refresh_preserves_legacy_and_seed_history(self):
        tools = os.pathsep.join([os.environ["PATH"], "/opt/homebrew/opt/e2fsprogs/sbin",
                                 "/usr/local/opt/e2fsprogs/sbin"])
        debugfs = shutil.which("debugfs", path=tools)
        mkfs = shutil.which("mke2fs", path=tools)
        files.native_available(required=True)
        self.assertTrue(debugfs and mkfs, "requires e2fsprogs")
        shutil.copy(files.SOURCE / "SampleFB2.fb2", self.source)
        entries = files.populate(self.source, self.home, koreader=True)
        (self.home / ".device-files.json").write_text(json.dumps(entries))
        legacy, = self.library.glob("*.metadata")
        image = self.work / "scratch.img"
        subprocess.run([mkfs, "-q", "-F", "-t", "ext4", "-d", self.home, image, "64M"],
                       check=True)

        def read(path):
            return subprocess.check_output([debugfs, "-R", f"cat {path}", image],
                                           stderr=subprocess.DEVNULL)

        for index in range(2):
            stage = self.work / f"stage-{index}"
            stage.mkdir()
            with patch.object(files, "SOURCE", self.source):
                self.assertEqual(files.update_home(stage, image, debugfs, True), index == 0)
            self.assertEqual(read(files.LIBRARY / legacy.name), legacy.read_bytes())
            self.assertEqual(json.loads(read("/.device-files.json")), entries)
            self.assertIn(BOOK, json.loads(read("/.fb2-seeds.json")))
