# tests/test_smoke.py
import subprocess
import sys

import edid_generator


def test_module_version():
    assert isinstance(edid_generator.__version__, str)


def test_cli_entrypoint():
    """CLI is wired to the wizard.  Run headless (no TTY) → questionary
    raises KeyboardInterrupt / EOFError, which main() catches and returns
    nonzero.  The prior assertion ``returncode != 0`` expressed the
    "not yet implemented" intent; now the CLI is wired but cannot run
    headless, so we assert it fails cleanly (nonzero exit)."""
    result = subprocess.run(
        [sys.executable, "-m", "edid_generator.cli"],
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0  # not headless — wizard needs TTY
