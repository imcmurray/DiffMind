"""Test the source tree these tests live in.

A virtualenv shared between git worktrees has an editable install pointing at
one checkout; without this, tests in another worktree import that other code.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
