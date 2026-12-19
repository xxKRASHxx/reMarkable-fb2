"""Stock upload evidence and guest isolation, without QEMU or a converter build."""

import io
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import call, patch

from scripts.sim import SOURCE, emulator, files, smoke_web, web
from scripts.sim.smoke_web import BOOKS, FICTION


BOOK = "12345678-aaaa-bbbb-cccc-0123456789ab"
DIGEST = "f" * 64


def evidence(**changes):
    entry = {"ID": BOOK, "Parent": FICTION, "Type": "DocumentType", "fileType": "epub"}
    records = {
        "root": [{"ID": BOOKS, "VisibleName": "Books", "Parent": "", "Type": "CollectionType"}],
        "Books": [{"ID": FICTION, "VisibleName": "Fiction", "Parent": BOOKS, "Type": "CollectionType"}],
        "before": [], "SampleFB2.fb2": 400, "rejected": [],
        "converted": f"{DIGEST}  Converted.epub",
        "destination": [], "Converted.epub": 201, "imported": [entry],
        "metadata": {"type": "DocumentType", "parent": FICTION},
        "content": {"fileType": "epub"},
        "native": f"{DIGEST}  /home{files.LIBRARY}/{BOOK}.epub",
        "done": "STOCK_DONE",
    }
    records.update(changes)
    lines = [value if isinstance(value, str) else f"{key} {json.dumps(value)}"
             for key, value in records.items()]
    return io.BytesIO(("\n".join(lines) + "\n").encode())


def destination_evidence(*, serialized=False, **parents):
    lines = evidence().getvalue().decode().splitlines()[:3]
    folders = {BOOKS: ("Books", ""), FICTION: ("Fiction", BOOKS)}
    native = {}
    hashes = {}

    def listing(label, parent):
        docs = [{"ID": uid, "VisibleName": title, "Parent": folder, "Type": "CollectionType"}
                for uid, (title, folder) in folders.items() if folder == parent]
        docs.extend({"ID": uid, "Parent": folder, "Type": "DocumentType", "fileType": "epub"}
                    for uid, folder in native.values() if folder == parent)
        lines.append(f"{label} {json.dumps(docs)}")

    def begin(fd, name, selected, header="-", other=None):
        listing(f"select:{fd}:{selected or 'root'}", selected)
        if other is not None:
            listing(f"other:{other or 'root'}", other)
        hashes[name] = f"{len(hashes) + 1:064x}"
        lines.append(f"begin:{fd}:{header} {hashes[name]}  {name}.epub")

    def finish(fd, name, selected, status="201"):
        lines.append(f"finish:{fd}:{name}.epub {status}")
        uid = f"12345678-aaaa-bbbb-cccc-{len(native) + 1:012x}"
        native[name] = (uid, parents.get(name, selected))

    if serialized:
        for a, b, first, second in [
            ("FirstNested", "NextRoot", FICTION, ""), ("FirstRoot", "NextNested", "", FICTION),
        ]:
            lines.extend([f"capture:{a} {first or 'root'}", f"capture:{b} {second or 'root'}"])
            listing(f"stale:{second or 'root'}", second)
            for name, selected in [(a, first), (b, second)]:
                begin(3, name, selected)
                if name == a:
                    lines.append(f"blocked:{name} producer")
                lines.append(f"blocked:{name} prefetch")
                finish(3, name, selected)
            listing(f"prefetch:{first or 'root'}", first)
        listing(f"select:3:{FICTION}", FICTION)
        lines.append("refuse:NoSelection selection")
        begin(3, "Lost", "")
        finish(3, "Lost", "", "unknown")
        lines.append("refuse:Queued uncertain")
    else:
        for name, selected, header, other in [
            ("Nested", FICTION, "-", None), ("Root", "", "root", None),
            ("NestedThenRoot", FICTION, FICTION, ""), ("RootThenNested", "", "root", FICTION),
        ]:
            begin(3, name, selected, header, other)
            finish(3, name, selected)
        for a, b, first, second, header in [
            ("StockA", "StockB", FICTION, "", "-"), ("TaggedA", "NativeB", "", FICTION, "root"),
        ]:
            begin(3, a, first, header)
            begin(4, b, second)
            finish(4, b, second)
            finish(3, a, first)
    listing("final:root", "")
    listing("final:Books", BOOKS)
    listing("final:Fiction", FICTION)
    for name, (uid, folder) in reversed(native.items()):
        lines.append(f"{hashes[name]}  /home{files.LIBRARY}/{uid}.epub")
        lines.append("metadata " + json.dumps({"type": "DocumentType", "parent": folder}))
        lines.append('content {"fileType":"epub"}')
    lines.append("SERIALIZED_DONE" if serialized else "DESTINATIONS_DONE")
    return ("\n".join(lines) + "\n").encode()


class StockUpload(unittest.TestCase):
    def setUp(self):
        output = patch("sys.stdout", new_callable=io.StringIO)
        self.output = output.start()
        self.addCleanup(output.stop)

    def test_rejects_wrong_status_extra_entries_and_mismatched_evidence(self):
        book = {"ID": BOOK, "Parent": FICTION, "Type": "DocumentType", "fileType": "epub"}
        for change in [
            {"SampleFB2.fb2": 201}, {"rejected": [book]}, {"destination": [book]},
            {"Converted.epub": 400}, {"imported": []}, {"imported": [book, book]},
            {"imported": [dict(book, Parent="")]}, {"imported": [dict(book, ID=BOOKS)]},
            {"imported": [dict(book, ID="not-a-uuid")]}, {"imported": [dict(book, fileType="pdf")]},
            {"metadata": {"type": "DocumentType", "parent": BOOKS}},
            {"content": {"fileType": "notebook"}},
            {"native": f"{'0' * 64}  /home{files.LIBRARY}/{BOOK}.epub"},
            {"native": f"{DIGEST}  /home{files.LIBRARY}/{FICTION}.epub"},
            {"done": "WEB_FAILED"},
        ]:
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                smoke_web.verify_stock(evidence(**change))

    def test_checks_all_destinations_by_digest_not_completion_or_listing_order(self):
        smoke_web.verify_stock(io.BytesIO(destination_evidence()), "destinations")
        self.assertEqual(self.output.getvalue().count("HTTP 201"), 8)

    def test_reports_all_wrong_destinations_even_on_201(self):
        stream = io.BytesIO(destination_evidence(NestedThenRoot="", RootThenNested=FICTION,
                                                 StockA="", TaggedA=FICTION))
        with self.assertRaisesRegex(RuntimeError, "NestedThenRoot, RootThenNested, StockA, TaggedA"):
            smoke_web.verify_stock(stream, "destinations")
        output = self.output.getvalue()
        self.assertIn(f"selected={FICTION}, observed=root", output)
        self.assertIn(f"selected=root, observed={FICTION}", output)
        self.assertEqual(output.count("SHA-256"), 8)

    def test_requires_exact_overlap_distinct_books_and_consistent_native_evidence(self):
        data = destination_evidence().decode()
        for old, new in [
            ("begin:3:root", "begin:3:-"), ("other:root", "other:Books"),
            ("select:4:root", "select:3:root"), ("StockA.epub 201", "StockA.epub 400"),
            ("finish:4:StockB.epub 201\nfinish:3:StockA.epub 201",
             "finish:3:StockA.epub 201\nfinish:4:StockB.epub 201"),
            (f"{2:064x}", f"{1:064x}"), (f"{8:064x}  /home", f"{9:064x}  /home"),
            ("000000000008.epub", "000000000007.epub"), ("000000000008.epub", "bad.epub"),
            ('"parent": ""', f'"parent": "{FICTION}"'), ('"fileType":"epub"', '"fileType":"pdf"'),
            ("DESTINATIONS_DONE", "WEB_FAILED"),
        ]:
            with self.subTest(old=old):
                self.assertIn(old, data)
                with self.assertRaises(RuntimeError):
                    smoke_web.verify_stock(io.BytesIO(data.replace(old, new, 1).encode()), "destinations")

    def test_serialized_verifies_even_the_unacknowledged_book_without_claiming_201(self):
        smoke_web.verify_stock(io.BytesIO(destination_evidence(serialized=True)), "serialized")
        output = self.output.getvalue()
        self.assertEqual(output.count("HTTP 201"), 4)
        self.assertEqual(output.count("SHA-256"), 5)
        self.assertIn("Lost.epub response unknown", output)
        wrong = destination_evidence(serialized=True, FirstNested="", NextRoot=FICTION, Lost=FICTION)
        with self.assertRaisesRegex(RuntimeError, "Stock destination mismatch: FirstNested, NextRoot, Lost"):
            smoke_web.verify_stock(io.BytesIO(wrong), "serialized")

    def test_serialized_requires_contention_reselection_and_no_replay(self):
        data = destination_evidence(serialized=True).decode()
        for old, new in [
            (f"capture:FirstNested {FICTION}", "capture:FirstNested root"),
            ("stale:root", "stale:Books"), (f"select:3:{FICTION}", "select:3:root"),
            ("blocked:FirstNested producer\n", ""), ("blocked:NextNested prefetch\n", ""),
            ("blocked:NextRoot prefetch\nfinish:3:NextRoot.epub 201",
             "finish:3:NextRoot.epub 201\nblocked:NextRoot prefetch"),
            ("refuse:NoSelection selection", "begin:3:- NoSelection.epub"),
            ("finish:3:Lost.epub unknown", "finish:3:Lost.epub 201"),
            ("refuse:Queued uncertain", "select:3:root []\nrefuse:Queued uncertain"),
            (f"{5:064x}  /home", f"{3:064x}  /home"), ("SERIALIZED_DONE", "DESTINATIONS_DONE"),
        ]:
            with self.subTest(old=old):
                self.assertIn(old, data)
                with self.assertRaises(RuntimeError):
                    smoke_web.verify_stock(io.BytesIO(data.replace(old, new, 1).encode()), "serialized")

    def test_only_fixture_crosses_console_and_guest_is_discarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            converter = root / "fb2-convert"
            converter.write_bytes(b"guest binary")

            def disposable(work, *, headless):
                self.assertTrue(headless)
                home = work / "home"
                self.assertEqual({p.name for p in (home / "root").iterdir()}, {"control", ".local"})
                self.assertEqual({p.name for p in (home / "root/control").iterdir()},
                                 {"stock-upload.sh", "fb2-convert", ".disposable"})
                self.assertFalse(list(home.rglob("*.fb2")))
                self.assertFalse(list(home.rglob("*.epub")))
                self.assertEqual({p.stem for p in home.rglob("*.metadata")}, {BOOKS, FICTION})
                return ["qemu"]

            with (patch.object(emulator, "checkout", return_value=root / "eink-emulator"),
                  patch.object(emulator, "disposable_command", side_effect=disposable),
                  patch.object(socket, "socket") as sock,
                  patch.object(subprocess, "Popen") as launch,
                  patch.object(web, "boot", return_value=False) as boot,
                  patch.object(web, "Relay") as relay):
                serial = sock.return_value.__enter__.return_value
                serial.makefile.return_value = io.BytesIO(b"SEND\n" + evidence().getvalue())
                smoke_web.stock_control(converter)
                self.assertIn("Stock FB2: HTTP 400", self.output.getvalue())
                self.assertIn(f"UUID {BOOK}, SHA-256 {DIGEST}", self.output.getvalue())
                launch.assert_called_once_with(["qemu", "-nic", "none"])
                self.assertEqual(boot.call_args.args[-1], "control")
                relay.assert_not_called()
                data = (SOURCE / files.DEMO).read_bytes()
                header = f"{len(data)} {files.DEMO_SHA} {web.STOCK_JS} {BOOKS} {FICTION}\n"
                self.assertEqual(serial.sendall.call_args_list, [call(header.encode()), call(data)])

                serial.makefile.return_value = io.BytesIO(b"WEB_FAILED\n")
                with self.assertRaises(RuntimeError):
                    smoke_web.stock_control(converter)
                self.assertEqual(serial.sendall.call_args_list[-1], call(header.encode()))
                self.assertEqual(serial.sendall.call_count, 3)

                serial.makefile.return_value = io.BytesIO(b"SEND\n" + destination_evidence(StockA=""))
                with self.assertRaisesRegex(RuntimeError, "Stock destination mismatch: StockA"):
                    smoke_web.stock_control(converter, "destinations")
                self.assertEqual(serial.sendall.call_args_list[-2:],
                                 [call((header.rstrip() + " destinations\n").encode()), call(data)])
                serial.makefile.return_value = io.BytesIO(b"SEND\n" + destination_evidence(serialized=True))
                smoke_web.stock_control(converter, "serialized")
                self.assertEqual(serial.sendall.call_args_list[-2:],
                                 [call((header.rstrip() + " serialized\n").encode()), call(data)])
                relay.assert_not_called()
                self.assertEqual(launch.return_value.__enter__.return_value.terminate.call_count, 4)
                self.assertEqual(list(root.iterdir()), [converter])
