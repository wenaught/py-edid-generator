"""EDID decode helpers — port of JS ``tests/helpers.mjs``.

Provides:
  - ``generate_edid(config)`` — thin wrapper over ``build_edid_binary``.
  - ``generate_and_decode(config)`` — generate + run edid-decode + parse.
  - ``run_edid_decode(binary)`` — write temp bin, run edid-decode, parse result.
  - ``parse_edid_decode_output(text)`` — regex-based parser of edid-decode output.
  - ``parse_conformity(text)`` — extract passes/warnings/fails.
  - ``parse_xml_to_json(xml)`` — parse edid-decode XML output.
  - ``verify_checksums(binary)`` — per-128-byte block checksum validation.
  - ``filter_inherent_warnings(warnings)`` — filter spec-limitation warnings.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from typing import Any

from edid_generator.classification import classify_modes
from edid_generator.constants import AUDIO_CONFIGS
from edid_generator.encoding import build_edid_binary
from edid_generator.timing import compute_timing


# ============================================================================
# generate_edid — port of JS generateEdid (helpers.mjs L25–53)
# ============================================================================

def generate_edid(config: dict) -> dict:
    """Generate an EDID binary from a simplified config object.

    Parameters
    ----------
    config :
        ``{displayName, mfgId, iface, colorDepth, dpi, hdr, audio, modes}``
        Defaults: displayName='TestDisplay', mfgId='TST', iface='HDMI',
        colorDepth=8, dpi=96, hdr=False, audio=None,
        modes=[{width:1920, height:1080, rates:[60]}].

    Returns
    -------
    dict with keys ``binary``, ``state``, ``timings``, ``classification``.
    """
    display_name = config.get("displayName", "TestDisplay")
    mfg_id = config.get("mfgId", "TST")
    iface = config.get("iface", "HDMI")
    color_depth = config.get("colorDepth", 8)
    dpi = config.get("dpi", 96)
    hdr = config.get("hdr", False)
    audio_name = config.get("audio")
    modes = config.get("modes", [{"width": 1920, "height": 1080, "rates": [60]}])

    audio_config = AUDIO_CONFIGS[audio_name] if audio_name else None

    state = {
        "displayName": display_name,
        "mfgId": mfg_id,
        "iface": iface,
        "colorDepth": color_depth,
        "dpi": dpi,
        "hdr": hdr,
        "audio": audio_config,
    }

    timings: list[dict] = []
    for mode in modes:
        for rate in mode["rates"]:
            timings.append(compute_timing(mode["width"], mode["height"], rate))

    classification = classify_modes(timings, color_depth)
    binary = build_edid_binary(state, timings)

    return {"binary": binary, "state": state, "timings": timings, "classification": classification}


# ============================================================================
# generate_and_decode — port of JS generateAndDecode (edid.test.mjs L10–15)
# ============================================================================

def generate_and_decode(config: dict) -> dict:
    """Generate an EDID, run edid-decode, and parse output.

    Returns dict with keys ``binary``, ``state``, ``timings``,
    ``classification``, ``decode``, ``parsed``.
    """
    result = generate_edid(config)
    decode = run_edid_decode(result["binary"])
    parsed = parse_edid_decode_output(decode["text"])
    return {**result, "decode": decode, "parsed": parsed}


# ============================================================================
# run_edid_decode — port of JS runEdidDecode (helpers.mjs L60–105)
# ============================================================================

def run_edid_decode(binary: bytes) -> dict[str, Any]:
    """Write binary to a temp file, run edid-decode, return parsed results.

    Returns ``{text, xml_json, passes, warnings, fails}``.
    Cleans up temp directory in ``finally``.
    """
    with tempfile.TemporaryDirectory(prefix="edid-test-") as tmpdir:
        bin_path = f"{tmpdir}/edid.bin"
        xml_path = f"{tmpdir}/edid.xml"

        with open(bin_path, "wb") as f:
            f.write(binary)

        # Run edid-decode --skip-hex-dump --check
        text = ""
        try:
            proc = subprocess.run(
                ["edid-decode", "--skip-hex-dump", "--check", bin_path],
                capture_output=True,
                text=True,
                timeout=10,
            )
            text = proc.stdout + proc.stderr
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            pass

        # Run edid-decode -o xml
        xml_json = None
        try:
            subprocess.run(
                ["edid-decode", "-o", "xml", bin_path, xml_path],
                capture_output=True,
                text=True,
                timeout=10,
            )
            with open(xml_path, "r") as f:
                xml_content = f.read()
            xml_json = parse_xml_to_json(xml_content)
        except (FileNotFoundError, OSError):
            pass

        parsed = parse_conformity(text)

        return {
            "text": text,
            "xmlJson": xml_json,
            "passes": parsed["passes"],
            "warnings": parsed["warnings"],
            "fails": parsed["fails"],
        }


# ============================================================================
# parse_edid_decode_output — port of JS parseEdidDecodeOutput (helpers.mjs L110–287)
# ============================================================================

def parse_edid_decode_output(text: str) -> dict[str, Any]:
    """Parse edid-decode text output into structured JSON.

    Keeps the same field names in snake_case as the JS camelCase.
    """
    result: dict[str, Any] = {
        "version": None,
        "manufacturer": None,
        "displayName": None,
        "serialNumber": None,
        "imageSize": None,
        "gamma": None,
        "colorDepth": None,
        "interface": None,
        "dtds": [],
        "vics": [],
        "hdmi": None,
        "hdmiForum": None,
        "audio": None,
        "speakers": [],
        "hdr": None,
        "colorimetry": [],
        "conformity": None,
    }

    # EDID version
    version_match = re.search(r"EDID Structure Version & Revision:\s*(\d+\.\d+)", text)
    if version_match:
        result["version"] = version_match.group(1)

    # Manufacturer
    mfg_match = re.search(r"Manufacturer:\s*(\w+)", text)
    if mfg_match:
        result["manufacturer"] = mfg_match.group(1)

    # Display name
    name_match = re.search(r"Display Product Name:\s*'([^']+)'", text)
    if name_match:
        result["displayName"] = name_match.group(1)

    # Serial number
    serial_match = re.search(r"Display Product Serial Number:\s*'([^']+)'", text)
    if serial_match:
        result["serialNumber"] = serial_match.group(1)

    # Image size
    size_match = re.search(r"Maximum image size:\s*(\d+)\s*cm\s*x\s*(\d+)\s*cm", text)
    if size_match:
        result["imageSize"] = {"h": int(size_match.group(1)), "v": int(size_match.group(2))}

    # Gamma
    gamma_match = re.search(r"Gamma:\s*([\d.]+)", text)
    if gamma_match:
        result["gamma"] = float(gamma_match.group(1))

    # Color depth (EDID 1.4)
    depth_match = re.search(r"Bits per primary color channel:\s*(\d+)", text)
    if depth_match:
        result["colorDepth"] = int(depth_match.group(1))

    # Interface (EDID 1.4)
    iface_match = re.search(r"DisplayPort interface", text)
    if iface_match:
        result["interface"] = "DisplayPort"
    hdmi_iface_match = re.search(r"HDMI-a interface", text)
    if hdmi_iface_match:
        result["interface"] = "HDMI-a"

    # DTDs — real edid-decode 1.32.0 format:
    #   DTD 1:  1920x1080   60.000000 Hz  16:9     67.500 kHz    148.500000 MHz (508 mm x 286 mm)
    #              Hfront   88 Hsync  44 Hback  148 Hpol P
    #              Vfront    4 Vsync   5 Vback   36 Vpol P
    dtd_regex = re.compile(
        r"DTD\s+\d+:\s+"
        r"(\d+)x(\d+)\s+([\d.]+)\s+Hz\s+"
        r"[\d:]+\s+([\d.]+)\s+kHz\s+([\d.]+)\s*MHz"
        r"[^\n]*\n"
        r"\s+Hfront\s+(\d+)\s+Hsync\s+(\d+)\s+Hback\s+(\d+)\s+Hpol\s+(\w)\n"
        r"\s+Vfront\s+(\d+)\s+Vsync\s+(\d+)\s+Vback\s+(\d+)\s+Vpol\s+(\w)",
        re.MULTILINE,
    )
    for dtd_match in dtd_regex.finditer(text):
        result["dtds"].append({
            "width": int(dtd_match.group(1)),
            "height": int(dtd_match.group(2)),
            "refresh": float(dtd_match.group(3)),
            "hFreqKhz": float(dtd_match.group(4)),
            "pixelClockMhz": float(dtd_match.group(5)),
            "hfront": int(dtd_match.group(6)),
            "hsync": int(dtd_match.group(7)),
            "hback": int(dtd_match.group(8)),
            "hpol": dtd_match.group(9),
            "vfront": int(dtd_match.group(10)),
            "vsync": int(dtd_match.group(11)),
            "vback": int(dtd_match.group(12)),
            "vpol": dtd_match.group(13),
        })

    # VICs — real format: `VIC  16:  1920x1080...`
    vic_regex = re.compile(r"VIC\s+(\d+):")
    for vic_match in vic_regex.finditer(text):
        result["vics"].append(int(vic_match.group(1)))

    # HDMI VSDB
    hdmi_vsdb_section = re.search(
        r"Vendor-Specific Data Block \(HDMI\), OUI 00-0C-03:([\s\S]*?)"
        r"(?=\n  \w|\n\n|Vendor-Specific|Video Capability|Audio Data|"
        r"Speaker Allocation|Colorimetry|HDR Static|Checksum)",
        text,
    )
    if hdmi_vsdb_section:
        hdmi_text = hdmi_vsdb_section.group(1)
        result["hdmi"] = {
            "maxTmds": None,
            "dc30bit": False,
            "dc36bit": False,
            "dcY444": False,
        }
        tmds_match = re.search(r"Maximum TMDS clock:\s*(\d+)\s*MHz", hdmi_text)
        if tmds_match:
            result["hdmi"]["maxTmds"] = int(tmds_match.group(1))
        result["hdmi"]["dc30bit"] = bool(re.search(r"DC_30bit", hdmi_text))
        result["hdmi"]["dc36bit"] = bool(re.search(r"DC_36bit", hdmi_text))
        result["hdmi"]["dcY444"] = bool(re.search(r"DC_Y444", hdmi_text))

    # HDMI Forum VSDB — real format:
    #   Vendor-Specific Data Block (HDMI Forum), OUI C4-5D-D8:
    #     Version: 1
    #     Maximum TMDS Character Rate: 600 MHz
    #     Max Fixed Rate Link: 3 and 6 Gbps per lane on 3 lanes
    #     Supports VESA DSC 1.2a compression
    hf_vsdb_section = re.search(
        r"Vendor-Specific Data Block \(HDMI Forum\), OUI C4-5D-D8:([\s\S]*?)"
        r"(?=\n  \w|\n\n|Audio Data|Speaker Allocation|Video Capability|"
        r"Colorimetry|HDR Static|Checksum)",
        text,
    )
    if hf_vsdb_section:
        hf_text = hf_vsdb_section.group(1)
        result["hdmiForum"] = {
            "maxTmds": None,
            "frl": None,
            "dsc": False,
        }
        hf_tmds_match = re.search(r"Maximum TMDS Character Rate:\s*(\d+)", hf_text)
        if hf_tmds_match:
            result["hdmiForum"]["maxTmds"] = int(hf_tmds_match.group(1))
        frl_match = re.search(r"Max Fixed Rate Link:\s*(.+)", hf_text)
        if frl_match:
            result["hdmiForum"]["frl"] = frl_match.group(1).strip()
        result["hdmiForum"]["dsc"] = bool(re.search(r"Supports VESA DSC", hf_text))

    # Audio Data Block — real format:
    #   Audio Data Block:
    #     Linear PCM:
    #       Max channels: 6
    #       Supported sample rates (kHz): 48 44.1 32
    #       Supported sample sizes (bits): 24 20 16
    audio_section = re.search(
        r"Audio Data Block:([\s\S]*?)"
        r"(?=\n  \w|\n\n|Speaker Allocation|Video Capability|"
        r"Colorimetry|HDR Static|Checksum)",
        text,
    )
    if audio_section:
        audio_text = audio_section.group(1)
        result["audio"] = {
            "format": None,
            "maxChannels": None,
            "sampleRates": [],
            "sampleSizes": [],
        }
        if re.search(r"Linear PCM", audio_text):
            result["audio"]["format"] = "Linear PCM"
        ch_match = re.search(r"Max channels:\s*(\d+)", audio_text)
        if ch_match:
            result["audio"]["maxChannels"] = int(ch_match.group(1))
        rate_match = re.search(r"Supported sample rates \(kHz\):\s*(.+)", audio_text)
        if rate_match:
            result["audio"]["sampleRates"] = [
                float(x) for x in rate_match.group(1).strip().split()
            ]
        size_match = re.search(r"Supported sample sizes \(bits\):\s*(.+)", audio_text)
        if size_match:
            result["audio"]["sampleSizes"] = [
                int(x) for x in size_match.group(1).strip().split()
            ]

    # Speaker Allocation — real format:
    #   Speaker Allocation Data Block:
    #     FL/FR - Front Left/Right
    #     LFE1 - Low Frequency Effects 1
    speaker_section = re.search(
        r"Speaker Allocation Data Block:([\s\S]*?)"
        r"(?=\n  \w|\n\n|Video Capability|Colorimetry|HDR Static|Checksum)",
        text,
    )
    if speaker_section:
        speaker_lines = re.findall(
            r"^\s+(\S+)\s+-\s+.+$", speaker_section.group(1), re.MULTILINE
        )
        if speaker_lines:
            result["speakers"] = speaker_lines

    # HDR Static Metadata — real format:
    #   HDR Static Metadata Data Block:
    #     Electro optical transfer functions:
    #       Traditional gamma - SDR luminance range
    #       SMPTE ST2084
    hdr_section = re.search(
        r"HDR Static Metadata Data Block:([\s\S]*?)"
        r"(?=\n  \w|\n\n|Checksum)",
        text,
    )
    if hdr_section:
        hdr_text = hdr_section.group(1)
        result["hdr"] = {"eotfs": []}
        eotf_section = re.search(
            r"Electro optical transfer functions:([\s\S]*?)(?=\n\s{4}Supported|$)",
            hdr_text,
        )
        if eotf_section:
            eotf_lines = re.findall(r"^\s+(.+)$", eotf_section.group(1), re.MULTILINE)
            if eotf_lines:
                result["hdr"]["eotfs"] = [l.strip() for l in eotf_lines]

    # Colorimetry — real format:
    #   Colorimetry Data Block:
    #     BT2020RGB
    #     sRGB
    colorimetry_section = re.search(
        r"Colorimetry Data Block:([\s\S]*?)"
        r"(?=\n  \w|\n\n|HDR Static|Checksum)",
        text,
    )
    if colorimetry_section:
        color_lines = re.findall(
            r"^\s+(\S.+)$", colorimetry_section.group(1), re.MULTILINE
        )
        if color_lines:
            result["colorimetry"] = [l.strip() for l in color_lines]

    # Conformity
    conformity_match = re.search(r"EDID conformity:\s*(\w+)", text)
    if conformity_match:
        result["conformity"] = conformity_match.group(1)

    return result


# ============================================================================
# parse_conformity — port of JS parseConformity (helpers.mjs L292–320)
# ============================================================================

def parse_conformity(text: str) -> dict:
    """Parse conformity, warnings, and failures from edid-decode output."""
    passes = bool(re.search(r"EDID conformity: PASS", text))

    warnings: list[str] = []
    warning_section = re.search(
        r"Warnings:\n([\s\S]*?)(?=\n\s*EDID conformity|\n\s*Failures:)", text
    )
    if warning_section:
        lines = re.findall(r"^    \S.+", warning_section.group(1), re.MULTILINE)
        if lines:
            for l in lines:
                trimmed = l.strip()
                if trimmed and not trimmed.startswith("Block "):
                    warnings.append(trimmed)

    fails: list[str] = []
    fail_section = re.search(r"Failures:\n([\s\S]*?)(?=\n\s*EDID conformity|$)", text)
    if fail_section:
        lines = re.findall(r"^\s+\S.+", fail_section.group(1), re.MULTILINE)
        if lines:
            for l in lines:
                trimmed = l.strip()
                if trimmed and not trimmed.startswith("Block "):
                    fails.append(trimmed)

    return {"passes": passes, "warnings": warnings, "fails": fails}


# ============================================================================
# parse_xml_to_json — port of JS parseXmlToJson (helpers.mjs L326–337)
# ============================================================================

def parse_xml_to_json(xml: str) -> dict:
    """Convert edid-decode XML output to JSON.

    XML is trivial: ``<BLOCK0>hex</BLOCK0><BLOCK1>hex</BLOCK1>...``
    """
    blocks: list[dict] = []
    block_regex = re.compile(r"<BLOCK(\d+)>([0-9A-Fa-f]+)</BLOCK\d+>")
    for match in block_regex.finditer(xml):
        blocks.append({
            "index": int(match.group(1)),
            "hex": match.group(2),
        })
    return {"blocks": blocks}


# ============================================================================
# verify_checksums — port of JS verifyChecksums (helpers.mjs L342–353)
# ============================================================================

def verify_checksums(binary: bytes) -> list[dict]:
    """Verify EDID block checksums. Each 128-byte block must sum to 0 mod 256."""
    block_count = len(binary) // 128
    results: list[dict] = []
    for i in range(block_count):
        s = 0
        for j in range(128):
            s += binary[i * 128 + j]
        results.append({"block": i, "valid": (s & 0xff) == 0})
    return results


# ============================================================================
# filter_inherent_warnings — port of JS filterInherentWarnings (edid.test.mjs L23–34)
# ============================================================================

def filter_inherent_warnings(warnings: list[str]) -> list[str]:
    """Filter out inherent EDID spec limitation warnings.

    - VIC/DTD mismatch: DTD format can't exactly represent some VIC clocks
    - Range limits: extreme timings exceed EDID 1.3/1.4 max representable freqs
    - Multi-aspect-ratio displays: DTD physical size mismatch
    """
    _INHERENT = [
        "and the first DTD are not identical",
        "out of range of the Monitor Ranges",
        "Horizontal Freq",
        "Maximum Clock",
        "Vertical Freq",
        "Image size",
    ]
    return [
        w for w in warnings
        if not any(kw in w for kw in _INHERENT)
    ]
