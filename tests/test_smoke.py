# tests/test_smoke.py
import edid_generator
import subprocess
import sys

def test_module_version():
    assert isinstance(edid_generator.__version__, str)

def test_cli_entrypoint():
    result = subprocess.run([sys.executable, "-m", "edid_generator"], capture_output=True, text=True)
    assert result.returncode != 0  # not yet implemented
