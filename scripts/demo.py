"""Run the whole pricer end to end on the sample data.

Usage: python3 scripts/demo.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cds_pricer.cli import main

if __name__ == "__main__":
    for argv in (
        ["summary"],
        ["price", "Kranji"],
        ["bootstrap"],
        ["implied", "--spread-bps", "130", "--recovery", "0.35"],
        ["shock", "Jurong", "--shock-bps", "200"],
    ):
        print("=" * 72)
        print("$ python3 -m cds_pricer", " ".join(argv))
        print()
        main(argv)
        print()
