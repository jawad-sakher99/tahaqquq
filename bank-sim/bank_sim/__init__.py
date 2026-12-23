"""Development only: synthetic bank statements with an answer key. Never real bank data."""

import sys
from pathlib import Path

# The simulator writes codes with the app's own alphabet and check character, and nothing else from the app.
_BACKEND = str(Path(__file__).resolve().parents[2] / "backend")
if _BACKEND not in sys.path:
    sys.path.append(_BACKEND)
