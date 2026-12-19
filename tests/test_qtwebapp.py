"""Host-only checks for the unmodified QtWebApp control. No vendor files required."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.sim import qtwebapp as build, qtwebapp_abi as abi


class Control(unittest.TestCase):
    def test_exact_layout_mode_builds_twice_and_never_boots(self):
        with (tempfile.TemporaryDirectory() as tmp, patch.object(build, "CACHE", Path(tmp)),
              patch("sys.argv", ["qtwebapp", "--check-stock-elf"]), patch("builtins.print"),
              patch.object(build.emulator, "checkout", return_value=Path(tmp)),
              patch.object(build, "verify"), patch.object(build, "fetch"),
              patch.object(build, "container") as container, patch.object(build, "compare") as compare,
              patch.object(build, "stock_maps") as boot, patch.object(build, "inspect") as inspect):
            build.main()
            self.assertEqual(container.call_count, 2)
            for call in container.call_args_list:
                self.assertEqual(call.args[1], ["bash", "/build.sh", "check-stock-elf"])
            first, second = compare.call_args.args
            self.assertNotEqual(first, second)
            self.assertTrue(first.parent.name.startswith("layout-"))
            self.assertEqual(inspect.call_args.args[1], first)
            self.assertTrue(inspect.call_args.kwargs["check_stock_elf"])
            boot.assert_not_called()

    def test_allocated_sections_and_code_checked_before_and_after_install(self):
        headers = """Build ID: abc123
          LOAD 0 0 0 8 8 R E 0x10000
          [ 1] .text PROGBITS 00 00 02 00 AX 0 0 1
          [ 2] .rodata PROGBITS 02 02 02 00 A 0 0 1
          [ 3] .dynamic DYNAMIC 04 04 01 00 WA 0 0 1
          [ 4] .dynsym DYNSYM 05 05 01 00 A 0 0 1
          [ 5] .dynstr STRTAB 06 06 01 00 A 0 0 1
          [ 6] .bss NOBITS 07 07 10 00 WA 0 0 1
          [ 7] .comment PROGBITS 00 07 01 00 MS 0 0 1"""
        with (tempfile.TemporaryDirectory() as tmp, patch("builtins.print"),
              patch.object(abi, "readelf", return_value=headers)):
            original = Path(tmp) / "stock"
            installed = Path(tmp) / build.HTTP
            linked = Path(tmp) / "unstripped.so"
            original.write_bytes(b"12345678")
            self.assertEqual(abi.layout(original), {
                ".text": b"12", ".rodata": b"34", ".dynamic": b"5", ".dynsym": b"6", ".dynstr": b"7",
            })
            for changed in (linked, installed):
                linked.write_bytes(original.read_bytes())
                installed.write_bytes(original.read_bytes())
                changed.write_bytes(b"X2345678")
                with self.assertRaisesRegex(ValueError, "Code differs"):
                    abi.report_layout(original, installed)

    def test_upload_mode_has_no_emulator_or_network(self):
        with (tempfile.TemporaryDirectory() as tmp, patch.object(build, "CACHE", Path(tmp)),
              patch("sys.argv", ["qtwebapp", "--test-upload", tmp]),
              patch.object(build, "fetch", side_effect=[Path(tmp) / "source", Path(tmp) / "sdk"]),
              patch.object(build.emulator, "checkout") as checkout, patch("subprocess.run") as run):
            for name in ("fb2-convert", "check-epub"):
                (Path(tmp) / name).touch()
            build.main()
            checkout.assert_not_called()
            args = run.call_args.args[0]
            self.assertEqual(args[args.index("--network") + 1], "none")
            self.assertIn("size=16m,mode=0700", args[args.index("--tmpfs") + 1])
            mounts = [args[i + 1].split(":", 1)[1] for i, arg in enumerate(args) if arg == "-v"]
            self.assertCountEqual(mounts, ["/sdk.sh:ro", "/source.tar.gz:ro", "/build.sh:ro", "/out",
                                           "/tools/fb2-convert:ro", "/tools/check-epub:ro", "/test:ro",
                                           "/sample.fb2:ro"])
            self.assertEqual(args[-1], "test-upload")

    def test_connected_mode_keeps_page_out_of_container_and_uses_stdio(self):
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run") as run:
            work = Path(tmp)
            for name in ("fb2-convert", "check-epub"):
                (work / name).touch()
            build.build(work / "out", work / "source", work / "sdk", work, b"page fixture")
            args = run.call_args.args[0]
            self.assertEqual(args[:3], ["node", build.ROOT / "tests/qtwebapp_browser.js", "run"])
            self.assertEqual(run.call_args.kwargs["input"], b"page fixture")
            self.assertEqual(args[args.index("--network") + 1], "none")
            self.assertIn("-i", args)
            self.assertNotIn("-p", args)
            self.assertEqual(args[-2:], ["test-upload", "browser"])
            self.assertFalse(any("rootfs" in str(arg) or "index.js" in str(arg) for arg in args))

    def test_corrupt_cached_input_never_runs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(build, "CACHE", Path(tmp)):
            (Path(tmp) / "sdk.sh").write_bytes(b"not the vendor installer")
            with patch("subprocess.run") as run, self.assertRaises(ValueError):
                build.fetch("sdk.sh", build.SDK_SHA, ["curl"])
            run.assert_not_called()

    def test_compare_checks_unstripped_too(self):
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print"):
            first, second = Path(tmp) / "first", Path(tmp) / "second"
            for directory in (first, second):
                directory.mkdir()
                for name in (build.HTTP, "unstripped.so", "layout.txt", "runtime.sha256",
                             "compile_commands.json", "link.txt"):
                    (directory / name).write_bytes(b"identical")
            build.compare(first, second)
            (second / "unstripped.so").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                build.compare(first, second)

    def test_versioned_imports_and_object_sizes(self):
        imports, exports = abi.symbols("""
            1: 0000 0 FUNC GLOBAL DEFAULT UND fn@Qt_6 (2)
            2: 0010 80 FUNC GLOBAL DEFAULT 14 fn@@Qt_6
            3: 0020 56 OBJECT GLOBAL DEFAULT 17 meta
            4: 0040 8 OBJECT GLOBAL HIDDEN 17 hidden
            5: 0000 0 FUNC WEAK DEFAULT UND optional
            6: 0050 64 FUNC GLOBAL DEFAULT 14 old@Qt_5
        """)
        self.assertEqual(imports, {"fn@Qt_6": ("FUNC", None)})
        self.assertEqual(set(exports), {"fn", "fn@Qt_6", "meta", "old@Qt_5"})
        self.assertFalse(abi.differences(imports, exports))
        self.assertEqual(abi.differences({"fn@Qt_5": ("FUNC", None), "meta": ("OBJECT", 24)},
                                         exports), ["fn@Qt_5", "meta"])

    def test_copy_relocations_count_even_when_executable_defines_them(self):
        x = SimpleNamespace(imports={f"qtwebapp_fn{i}": ("FUNC", None) for i in range(13)},
                            exports={f"qtwebapp_obj{i}": ("OBJECT", i) for i in (24, 56, 120)})
        records = [f"0010 0010 R_AARCH64_COPY 0010 {n} + 0" for n in x.exports]
        self.assertEqual(abi.requirements(x, "\n".join(records)), {**x.imports, **x.exports})
        with self.assertRaises(ValueError):
            abi.requirements(x, "\n".join(records[:-1]))

    def test_qt_metadata_requires_known_revision_and_valid_offset(self):
        row = ("465: 00005008 112 OBJECT UNIQUE DEFAULT 24 "
               "_ZN9QtPrivate25QMetaTypeInterfaceWrapperIN8qtwebapp12HttpListenerEE8metaTypeE")
        record = bytes.fromhex("0100 0800 a8000000")
        self.assertEqual(abi.qt_layouts(row, bytes(8) + record, 0x5000), {"HttpListener": (168, 8)})
        for data, address in [(record, 0x5000), (record, 0x5010), (bytes(8), 0x5008)]:
            with self.subTest(address=address), self.assertRaises(ValueError):
                abi.qt_layouts(row, data, address)

    def test_vtable_comparison_retains_slot_order_targets_addends_and_bytes(self):
        table = "12: 00005008 24 OBJECT WEAK DEFAULT 16 _ZTVN8qtwebapp12HttpListenerE"
        records = ("5010 0001 R_AARCH64_ABS64 f120 rtti + 0\n"
                   "5018 0002 R_AARCH64_ABS64 f130 method + 0")

        def parse(text, data=bytes(32)):
            return abi.vtables(table, text, data, 0x5000)

        expected = parse(records)
        self.assertEqual(expected["HttpListener"][1][16], ("method", "+", "0"))
        self.assertEqual(parse(records.replace("f130", "f0f0")), expected)
        self.assertNotEqual(parse(records.replace("method", "other")), expected)
        self.assertNotEqual(parse(records.replace("+ 0", "+ 8")), expected)
        self.assertNotEqual(parse(records.replace("5018", "5008")), expected)
        self.assertNotEqual(parse(records, bytes(31) + b"x"), expected)
        for bad in ("", records.replace("5018", "5010"), records.replace("ABS64", "RELATIVE")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(bad)

    def test_only_stock_mapping_check_reaches_disposable_guest(self):
        def boot(serial, work, process, mode):
            self.assertEqual(mode, "control")
            files = [p.name for p in (work / "home").rglob("*") if p.is_file()]
            self.assertCountEqual(files, [".sim-web.sh", ".disposable", "stock-upload.sh"])
            lines = [f"{value}  {path}" for path, value in build.STOCK.items()]
            (work / "console.log").write_text("\n".join(lines))
            return False

        with (tempfile.TemporaryDirectory() as tmp, patch("builtins.print"),
              patch.object(build.emulator, "disposable_command", return_value=["qemu"]),
              patch.object(build.web, "boot", side_effect=boot), patch("subprocess.Popen") as launch):
            build.stock_maps(Path(tmp) / "checkout")
            launch.assert_called_once_with(["qemu", "-nic", "none"])
            launch.return_value.__enter__.return_value.terminate.assert_called_once()
            self.assertEqual(list(Path(tmp).iterdir()), [])
