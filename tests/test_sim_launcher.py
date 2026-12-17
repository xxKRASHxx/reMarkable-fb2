"""CLI and cold-start checks without a checkout, firmware, assets or saved disk."""

from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.sim import GUEST, SCRIPTS, __main__ as cli, demos, emulator, files, web


class Launcher(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.state = Path(state.name)
        self.checkout = self.state / "eink-emulator"
        self.checkout.mkdir()

    def test_native_headless_from_firmware_only(self):
        def machine(work, *args):
            return SimpleNamespace(disk=work / "disk.qcow2")

        launch = Mock(return_value=(["qemu", "-drive", "file=disk.qcow2", "-serial", "mon:stdio"], {}))
        modules = {
            "eink_emulator.images.common": SimpleNamespace(find_tool=lambda name: name),
            "eink_emulator.launch": SimpleNamespace(
                LaunchOptions=Mock(), RuntimePaths=Mock(), launch_command=launch),
            "eink_emulator.qemu": SimpleNamespace(QEMU_IMG="qemu-img"),
            "eink_emulator.storage": SimpleNamespace(storage_lock=nullcontext, Machine=machine),
        }
        base = self.checkout / "firmware-base.qcow2"
        work = self.state / "scratch"
        (work / "home").mkdir(parents=True)
        with (patch.dict(sys.modules, modules),
              patch.object(emulator, "firmware_base", return_value=(base, {"drive_index": 0})) as firmware,
              patch.object(emulator, "home_partition", return_value=(8192, 40960)),
              patch.object(subprocess, "run") as run,
              patch.object(demos, "native"),
              patch.object(web, "launch_web") as relay):
            cli.launch(self.checkout, work, cli.parse_args(["native", "--headless"]))
        firmware.assert_called_once_with("remarkable-paper-pro")
        raw = work / "session.raw"
        convert, format_home = [call.args[0] for call in run.call_args_list]
        self.assertEqual(convert, ["qemu-img", "convert", "-f", "qcow2", "-O", "raw", base, raw])
        self.assertEqual(format_home[-5:], ["offset=8192", "-d", work / "home", raw, "10"])
        self.assertEqual((work / "home/.sim-web.sh").read_bytes(), (GUEST / "web-guest.sh").read_bytes())
        command = relay.call_args.args[1]
        self.assertEqual(command[command.index("-display") + 1], "none")
        self.assertIn(f"file={raw},if=sd,index=0,format=raw", command)
        self.assertTrue(relay.call_args.kwargs["require_fb2"])
        self.assertFalse((self.checkout / "machines").exists())

    def test_explicit_saved_mode_preserves_port_and_replaces_display(self):
        args = cli.parse_args(["web", "--saved", "remarkable2", "--port", "8101", "--headless"])
        with (patch.object(subprocess, "check_output", return_value="qemu -serial mon:stdio -display cocoa") as run,
              patch.object(web, "launch_web") as relay):
            cli.launch(self.checkout, self.state, args)
        run.assert_called_once_with(["./eink", "run", "remarkable2", "--dry-run"],
                                    cwd=self.checkout, text=True)
        command = relay.call_args.args[1]
        self.assertEqual(command.count("-display"), 1)
        self.assertEqual(command[-1], "none")
        self.assertEqual(relay.call_args.kwargs["port"], 8101)

    def test_native_does_not_fall_back_to_stock(self):
        with (patch.object(emulator, "checkout", return_value=self.checkout),
              patch.object(files, "ROOT", self.state),
              patch.object(files, "sync") as sync,
              patch.object(web, "launch_web") as relay):
            for args in (["native", "--headless"], ["sync", "paperpro", "--require-native"]):
                with self.assertRaisesRegex(FileNotFoundError, "Native FB2 unavailable"):
                    cli.main(args)
        sync.assert_not_called()
        relay.assert_not_called()
        self.assertEqual(list(self.state.iterdir()), [self.checkout])

    def test_install_refuses_missing_or_linked_disk(self):
        disk = self.checkout / "machines/paperpro/disk.qcow2"
        disk.parent.mkdir(parents=True)
        for linked in (False, True):
            if linked:
                target = self.state / "other"
                target.touch()
                disk.symlink_to(target)
            result = subprocess.run([SCRIPTS / "simulator.sh", "install"],
                                    env={**os.environ, "REMARKABLE_FB2_STATE": str(self.state)},
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Paper Pro instance is missing", result.stderr)
