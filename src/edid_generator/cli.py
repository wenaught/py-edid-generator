"""Thin CLI entry — delegates to the TUI wizard."""

import sys

from edid_generator.tui import main

__all__ = ["main"]

if __name__ == "__main__":
    sys.exit(main())
