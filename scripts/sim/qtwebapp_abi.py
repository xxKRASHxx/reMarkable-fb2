"""Read ELF metadata in the pinned build image. Never execute target binaries."""

import hashlib
from pathlib import Path
import re
import struct
import subprocess
import sys


def readelf(path, *options):
    return subprocess.check_output(["readelf", "-W", *options, path], text=True)


def symbols(table):
    """Keep versions and object sizes. Function code lengths are not ABI sizes."""
    imports, exports = {}, {}
    for line in table.splitlines():
        fields = line.split()
        if len(fields) < 8 or not fields[0].endswith(":"):
            continue
        _, _, size, kind, binding, visibility, section, name = fields[:8]
        if binding == "LOCAL" or visibility not in ("DEFAULT", "PROTECTED"):
            continue
        item = (kind, int(size, 0) if kind == "OBJECT" else None)
        if section == "UND":
            if binding != "WEAK":
                imports[name] = item
        else:
            exports[name.replace("@@", "@")] = item
            if "@@" in name:
                exports[name.split("@@")[0]] = item
    if not exports:
        raise ValueError("No dynamic exports found")
    return imports, exports


def differences(required, provided):
    return sorted(name for name, spec in required.items() if provided.get(name) != spec)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def qt_layouts(table, data, address):
    # Qt 6.8.2 qmetatype.h initializes QMetaTypeInterface with revision,
    # alignof(T), sizeof(T). Only QObject classes with this metadata are visible.
    layouts = {}
    for line in table.splitlines():
        match = re.search(r"QMetaTypeInterfaceWrapperIN8qtwebapp\d+(\w+)EE8metaTypeE$", line)
        if not match:
            continue
        offset = int(line.split()[1], 16) - address
        require(0 <= offset <= len(data) - 8, "Qt metatype outside .data")
        revision, alignment, size = struct.unpack_from("<HHI", data, offset)
        require(revision == 1 and alignment and size, "Unexpected Qt metatype")
        layouts[match[1]] = (size, alignment)
    return layouts


def vtables(table, relocations, data, address):
    # AArch64 RELA stores the target name and addend outside each vtable.
    # Compare those by slot, not by the target's link-time address. Retain
    # every raw table byte too, including entries without a relocation.
    records = [line.split() for line in relocations.splitlines() if "R_AARCH64_" in line]
    tables = {}
    for line in table.splitlines():
        match = re.search(r"_ZTVN8qtwebapp\d+(\w+)E$", line)
        if not match:
            continue
        fields = line.split()
        base, size = int(fields[1], 16), int(fields[2])
        start = base - address
        require(size > 0 and 0 <= start <= len(data) - size, "Vtable outside .data.rel.ro")
        entries = {}
        for row in records:
            offset = int(row[0], 16) - base
            if 0 <= offset < size:
                require(row[2] == "R_AARCH64_ABS64" and len(row) == 7 and offset % 8 == 0
                        and offset not in entries, "Unexpected vtable relocation")
                entries[offset] = tuple(row[4:])
        require(entries, "Missing vtable relocations")
        tables[match[1]] = (data[start:start + size], entries)
    return tables


def metadata(path):
    table = readelf(path, "--dyn-syms")
    sections = readelf(path, "-S")
    raw = path.read_bytes()

    def section(name):
        match = re.search(rf"\]\s+{re.escape(name)}\s+PROGBITS\s+(\w+)\s+(\w+)\s+(\w+)", sections)
        require(match, f"No {name} section in {path}")
        address, offset, length = (int(field, 16) for field in match.groups())
        require(length and offset + length <= len(raw), f"Invalid {name} section")
        return raw[offset:offset + length], address

    layouts = qt_layouts(table, *section(".data"))
    tables = vtables(table, readelf(path, "-r"), *section(".data.rel.ro"))
    return layouts, tables, {name: section(name)[0] for name in (".rodata", ".text")}


def compare_metadata(stock, candidate):
    layouts, tables, sections = metadata(stock)
    other_layouts, other_tables, other_sections = metadata(candidate)
    require(len(layouts) == 6 and layouts == other_layouts, "Qt metatype layout mismatch")
    print("Qt metatypes (size, alignment):", layouts, flush=True)
    require(len(tables) == 8 and tables == other_tables, "QtWebApp vtable mismatch")
    print("Matched vtables (relocations):", {k: len(v[1]) for k, v in tables.items()})
    for name, original in sections.items():
        built = other_sections[name]
        require(len(original) == len(built), f"{name} size mismatch")
        changed = sum(a != b for a, b in zip(original, built))
        print(f"{name}: {changed}/{len(original)} bytes differ; SHA-256 stock / candidate:",
              hashlib.sha256(original).hexdigest(), hashlib.sha256(built).hexdigest(), flush=True)
    require(sections[".rodata"] == other_sections[".rodata"], "Read-only data differs")


def layout(path):
    """Fingerprint file-backed allocated sections, without rewriting addresses or padding."""
    info = readelf(path, "-Sln")
    raw = path.read_bytes()
    build_id = re.search(r"Build ID: ([0-9a-f]+)", info)
    segments = re.findall(r"^\s*LOAD\s+(.+)$", info, re.MULTILINE)
    require(build_id and segments, f"Missing build ID or LOAD segments: {path}")
    print(path, len(raw), "bytes, SHA-256", hashlib.sha256(raw).hexdigest(),
          "build ID", build_id[1], flush=True)
    for segment in segments:
        print("  LOAD", segment, flush=True)
    sections = {}
    for line in info.splitlines():
        fields = re.match(r"^\s*\[\s*\d+\]\s+(\.\S+)\s+(\w+)\s+\w+\s+(\w+)\s+(\w+)\s+\w+\s+(\S+)", line)
        if not fields or "A" not in fields[5] or fields[2] == "NOBITS":
            continue
        name, offset, size = fields[1], int(fields[3], 16), int(fields[4], 16)
        require(name not in sections and offset + size <= len(raw), f"Invalid section {name}")
        sections[name] = raw[offset:offset + size]
    require({".text", ".rodata", ".dynamic", ".dynsym", ".dynstr"} <= sections.keys(),
            f"Incomplete allocated section table: {path}")
    return sections


def report_layout(stock, candidate):
    original = layout(stock)
    for path in (candidate.with_name("unstripped.so"), candidate):
        built = layout(path)
        changed = sorted(name for name in original.keys() | built.keys()
                         if original.get(name) != built.get(name))
        print("Allocated section contents differing from stock:", changed, flush=True)
        require(built[".text"] == original[".text"], f"Code differs from stock: {path}")


class Elf:
    def __init__(self, path):
        info = readelf(path, "-hldn")
        require(re.search(r"Class:\s+ELF64\b", info) and "little endian" in info
                and re.search(r"Machine:\s+AArch64\b", info), f"Not AArch64 ELF64 LE: {path}")
        self.needed = re.findall(r"\(NEEDED\).*?\[(.*?)\]", info)
        self.soname = re.findall(r"\(SONAME\).*?\[(.*?)\]", info)
        self.paths = re.findall(r"\((RUNPATH|RPATH)\).*?\[(.*?)\]", info)
        self.features = re.findall(r"AArch64 feature: (.*)", info)
        self.interp = re.findall(r"Requesting program interpreter: (.*?)\]", info)
        table = readelf(path, "--dyn-syms")
        self.imports, self.exports = symbols(table)
        # Strict control fingerprint, including binding, optional imports and
        # function lengths. These lengths alone are not ABI requirements.
        rows = (line.split() for line in table.splitlines())
        self.fingerprint = sorted((row[2:6], row[6] == "UND", row[7]) for row in rows
                                  if len(row) >= 8 and row[4] in ("GLOBAL", "WEAK", "UNIQUE"))
        if self.soname:
            require(re.search(r"Type:\s+DYN\b", info), f"Not a shared object: {path}")


def requirements(xochitl, relocations):
    # R_AARCH64_COPY entries appear as *definitions* in the executable.
    required = {n: spec for n, spec in xochitl.imports.items() if "qtwebapp" in n}
    copies = re.findall(r"R_AARCH64_COPY\s+\w+\s+(\S*qtwebapp\S*)", relocations)
    require(len(required) == 13 and len(copies) == 3, "Unexpected Xochitl QtWebApp requirements")
    required.update((name, xochitl.exports[name]) for name in copies)
    return required


def inspect(name):
    stock = Path("/stock")
    xochitl = Elf(stock / "xochitl")
    loader = "ld-linux-aarch64.so.1"
    require(xochitl.interp == [f"/lib/{loader}"], "Wrong program interpreter")
    original = Elf(stock / name)
    candidate = Elf(Path("/candidate") / name)
    soname = "libQtWebAppHttpServer.so.1"
    require(original.soname == candidate.soname == [soname] and soname in xochitl.needed,
            "HTTP library SONAME or Xochitl dependency mismatch")
    require(not original.interp and not candidate.interp, "Unexpected DSO interpreter")
    required = requirements(xochitl, readelf(stock / "xochitl", "-r"))
    for label, lib in (("stock", original), ("candidate", candidate)):
        versions = sorted({n.split("@")[1] for n in lib.imports if "@" in n})
        print(label, lib.soname, lib.paths, lib.features, lib.needed, versions, flush=True)
        missing = differences(required, lib.exports)
        require(not missing, f"{label} missing or incompatible Xochitl symbols: {missing}")
    print("Matched Xochitl: 13 imported functions and 3 COPY objects.", flush=True)
    require(original.needed == candidate.needed and original.paths == candidate.paths,
            "Library dependencies or search paths differ")
    require(original.features == candidate.features, "AArch64 ELF properties differ")
    compare_metadata(stock / name, Path("/candidate") / name)
    providers = {}
    for path in stock.iterdir():
        if path.name not in (name, "xochitl"):
            lib = Elf(path)
            require(len(lib.soname) == 1, f"Missing dependency SONAME: {path}")
            providers[lib.soname[0]] = lib.exports
    available = set(providers[loader])
    for dependency in candidate.needed:
        available.update(providers[dependency])
    for label, lib in (("stock", original), ("candidate", candidate)):
        unresolved = sorted(lib.imports.keys() - available)
        require(not unresolved, f"{label} missing versioned firmware imports: {unresolved}")
        print(f"{label}: {len(lib.imports)} strong imports resolved by name and version")
    missing = differences(original.exports, candidate.exports)
    extra = differences(candidate.exports, original.exports)
    print(f"Dynamic exports: stock {len(original.exports)}, candidate {len(candidate.exports)}")
    if missing or extra:
        print(f"Missing or changed: {missing}; new or changed: {extra}", flush=True)
    require(not missing and not extra and original.imports == candidate.imports,
            "Dynamic symbol sets or object sizes differ")
    require(original.fingerprint == candidate.fingerprint, "Dynamic symbol details differ")


if __name__ == "__main__":
    try:
        if sys.argv[2:] == ["--report-layout"]:
            report_layout(Path("/stock") / sys.argv[1], Path("/candidate") / sys.argv[1])
        inspect(sys.argv[1])
    except ValueError as error:
        sys.exit(f"QtWebApp control failed: {error}")
