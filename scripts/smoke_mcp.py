# Peining Zhang, peiniz1@uci.edu
"""Run the two-service smoke test from the repository root."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_coder.dev.smoke import main

if __name__ == "__main__":
    main()
