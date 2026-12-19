"""Converter failures selected by the test process, never by a request."""

import os
from pathlib import Path
import sys
import time
import zipfile


mode, path = sys.argv[1:]
output = Path(path)
if mode == "invalid":
    output.write_bytes(b"not an epub")
elif mode == "bad-spine":
    with zipfile.ZipFile(output, "x") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", '<container><rootfile full-path="book.opf"/></container>')
        book.writestr("book.opf", '<package><spine><itemref idref="missing"/></spine></package>')
elif mode == "oversize":
    with output.open("xb") as stream:
        stream.truncate(4 * 1024 * 1024 + 1)
elif mode in ("fail", "stall"):
    output.write_bytes(b"partial")
    if mode == "stall":
        output.with_suffix(".pid").write_text(str(os.getpid()))
        time.sleep(60)
    sys.exit(1)
else:
    raise ValueError(mode)
