"""Where the files kept out of this public repository are (D106, D108)."""

from pathlib import Path
from typing import Final

# The private/ submodule beside backend/, mounted at /private in the local
# stack. A hosted image has none.
PRIVATE_DIR: Final = Path(__file__).resolve().parents[4] / "private"
