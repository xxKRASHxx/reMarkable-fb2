"""Host-side support for the pinned reMarkable simulator."""

from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parent
GUEST = SCRIPTS / "sim/guest"
SOURCE = ROOT / "device-files"
