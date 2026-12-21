#!/usr/bin/env python3
"""Regenerate golden EDID fixtures from the JS edid-generator repo.

For each fixture config, writes a node script that imports buildEdidBinary,
computeTiming, and AUDIO_CONFIGS from the JS repo, builds the state and
timings the same way helpers.mjs does, calls buildEdidBinary(state, timings),
and prints hex.  Python hex-decodes into tests/fixtures/<name>.bin.

Run from the project root:
    python tests/regenerate_goldens.py

Binary provenance: every .bin in tests/fixtures/ is produced by running the
JS source code — NOT hand-written.
"""

import json
import os
import subprocess
import sys
import tempfile

# ---------------------------------------------------------------------------
# Fixture definitions (the "source of truth" matrix)
# ---------------------------------------------------------------------------

FIXTURES = [
    {
        "name": "hdmi_1080p60_8bpc",
        "config": {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "HDMI",
            "colorDepth": 8,
            "dpi": 96,
            "hdr": False,
            "audio": None,
            "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
        },
    },
    {
        "name": "dp_1080p60_8bpc",
        "config": {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "DisplayPort",
            "colorDepth": 8,
            "dpi": 96,
            "hdr": False,
            "audio": None,
            "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
        },
    },
    {
        "name": "hdmi_4k60_10bpc_hdr_audio71",
        "config": {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "HDMI",
            "colorDepth": 10,
            "dpi": 96,
            "hdr": True,
            "audio": "surround71",
            "modes": [{"width": 3840, "height": 2160, "rates": [60]}],
        },
    },
    {
        "name": "dp_1440p60_1440p120",
        "config": {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "DisplayPort",
            "colorDepth": 8,
            "dpi": 96,
            "hdr": False,
            "audio": None,
            "modes": [
                {"width": 2560, "height": 1440, "rates": [60, 120]},
            ],
        },
    },
    {
        "name": "hdmi_many_modes",
        "config": {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "HDMI",
            "colorDepth": 8,
            "dpi": 96,
            "hdr": False,
            "audio": None,
            "modes": [
                {"width": 1920, "height": 1080, "rates": [60, 120, 144]},
                {"width": 2560, "height": 1440, "rates": [60]},
                {"width": 3440, "height": 1440, "rates": [60]},
            ],
        },
    },
    {
        "name": "hdmi_8k120_12bpc",
        "config": {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "HDMI",
            "colorDepth": 12,
            "dpi": 96,
            "hdr": False,
            "audio": None,
            "modes": [{"width": 4096, "height": 2160, "rates": [120]}],
        },
    },
    {
        "name": "dp_ultrawide_3440x1440",
        "config": {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "DisplayPort",
            "colorDepth": 8,
            "dpi": 96,
            "hdr": False,
            "audio": None,
            "modes": [{"width": 3440, "height": 1440, "rates": [60]}],
        },
    },
    {
        "name": "hdmi_1080p240",
        "config": {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "HDMI",
            "colorDepth": 8,
            "dpi": 96,
            "hdr": False,
            "audio": None,
            "modes": [{"width": 1920, "height": 1080, "rates": [240]}],
        },
    },
]

# JS code that reads fixtures JSON from a file path argument,
# builds goldens the same way helpers.mjs does, and prints name=hex.
JS_CODE = """
import {{ buildEdidBinary }} from '{js_repo}/lib/edid-builder.mjs';
import {{ computeTiming }} from '{js_repo}/lib/cvt.mjs';
import {{ AUDIO_CONFIGS }} from '{js_repo}/lib/constants.mjs';
import {{ readFileSync }} from 'fs';

const fixtures = JSON.parse(readFileSync(process.argv[2], 'utf8'));

for (const entry of fixtures) {{
  const cfg = entry.config;
  const audioConfig = cfg.audio ? AUDIO_CONFIGS[cfg.audio] : null;

  const state = {{
    displayName: cfg.displayName,
    mfgId: cfg.mfgId.toUpperCase(),
    iface: cfg.iface,
    colorDepth: cfg.colorDepth,
    dpi: cfg.dpi || 96,
    hdr: cfg.hdr,
    audio: audioConfig,
  }};

  const timings = [];
  for (const mode of cfg.modes) {{
    for (const rate of mode.rates) {{
      timings.push(computeTiming(mode.width, mode.height, rate));
    }}
  }}

  const binary = buildEdidBinary(state, timings);
  const hex = binary.toString('hex');
  console.log(entry.name + '=' + hex);
}}
"""


def main():
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # JS repo is a sibling of py-edid-generator under /var/home/wenaught/Projects
    parent_projects = os.path.dirname(project_root)
    js_repo = os.path.join(parent_projects, "edid-generator")
    fixtures_dir = os.path.join(project_root, "tests", "fixtures")

    if not os.path.isdir(js_repo):
        print(f"ERROR: JS repo not found at {js_repo}", file=sys.stderr)
        sys.exit(1)

    os.makedirs(fixtures_dir, exist_ok=True)

    # Build JSON payload
    json_payload = json.dumps(FIXTURES)

    # Write JS and JSON to temp files in project root
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".mjs", delete=False, dir=project_root
    ) as f:
        f.write(JS_CODE.format(js_repo=js_repo))
        js_tmp = f.name

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, dir=project_root
    ) as f:
        f.write(json_payload)
        json_tmp = f.name

    try:
        result = subprocess.run(
            ["node", js_tmp, json_tmp],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            print(f"Node failed (exit {result.returncode}):", file=sys.stderr)
            print(result.stderr, file=sys.stderr)
            sys.exit(1)

        output_lines = result.stdout.strip().splitlines()
        for line in output_lines:
            eq_idx = line.index("=")
            name = line[:eq_idx]
            hex_str = line[eq_idx + 1 :]
            bin_data = bytes.fromhex(hex_str)
            path = os.path.join(fixtures_dir, name + ".bin")
            with open(path, "wb") as out:
                out.write(bin_data)
            size = len(bin_data)
            valid = size % 128 == 0
            print(f"  {name}.bin  {size} bytes  size%128={valid}")

    finally:
        os.unlink(js_tmp)
        os.unlink(json_tmp)

    print(f"\nDone. {len(FIXTURES)} fixtures written to {fixtures_dir}/")


if __name__ == "__main__":
    main()
