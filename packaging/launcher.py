"""PyInstaller entry script for BOMCompare.exe (opens the form; --self-test runs headless)."""

import sys

from bom_compare.ui.app import main

if __name__ == "__main__":
    sys.exit(main())
