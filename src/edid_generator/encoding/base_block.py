"""Base block builder — port of JS ``buildBaseBlock`` (edid-builder.mjs L147–250).

Produces the 128-byte EDID base block: header, manufacturer ID, version,
physical size, chromaticity, established/standard timings, descriptors,
extension count, and checksum.
"""

from __future__ import annotations

import math
from datetime import datetime

from ..constants import (
    COLOR_DEPTH_BITS,
    INTERFACE_BITS,
    SRGB_CHROMATICITY,
    BT2020_CHROMATICITY,
)
from ..timing import (
    build_standard_timings,
    compute_checksum,
    compute_display_size_mm,
    compute_established_timings,
    encode_display_name,
    encode_detailed_timing,
    encode_mfg_id,
    encode_range_limits,
    encode_serial_descriptor,
)


# VIC 1 timing parameters (640x480p@59.94Hz) for range limits calculation
VIC1_TIMING = {
    "pixelClockKhz": 25175,
    "hActive": 640,
    "hBlanking": 160,
    "vActive": 480,
    "vBlanking": 45,
    "refreshRate": 60,
}


def build_base_block(
    state: dict,
    base_block_timings: list[dict],
    extension_count: int,
    all_original_timings: list[dict],
    classification,
    max_display_id_clock_khz: int = 0,
    now: datetime | None = None,
) -> bytes:
    """Build a 128-byte EDID base block.

    Parameters
    ----------
    state:
        Generator state dict with keys ``mfgId``, ``iface``, ``colorDepth``,
        ``dpi``, ``hdr``, ``displayName``.
    base_block_timings:
        Timing dicts for the base block (JS *allTimings*).
    extension_count:
        Number of extension blocks that will follow.
    all_original_timings:
        The full original timings list (JS *allOriginalTimings*).
    classification:
        Classification dataclass (may be ``None``).
    max_display_id_clock_khz:
        Maximum DisplayID clock override.
    now:
        Injected datetime for deterministic week/year (defaults to now).

    Returns
    -------
    bytes
        128-byte EDID base block.
    """
    buf = bytearray(128)

    # 1. Header (bytes 0-7)
    buf[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"

    # 2. Manufacturer ID (bytes 8-9)
    mfg = state["mfgId"].upper()
    mfg_hi, mfg_lo = encode_mfg_id(mfg[0], mfg[1], mfg[2])
    buf[8] = mfg_hi
    buf[9] = mfg_lo

    # 3. Product code (bytes 10-11) and serial (bytes 12-15) — zeros
    buf[10] = 0
    buf[11] = 0
    buf[12] = 0
    buf[13] = 0
    buf[14] = 0
    buf[15] = 0

    # 4. Week/year (bytes 16-17) — JS formula port
    now = now or datetime.now()
    start = datetime(now.year, 1, 1)
    days_since = (now - start).days
    # Python weekday(): Mon=0..Sun=6
    # JS getDay():     Sun=0..Sat=6
    # startOfYear.getDay() → Python start.weekday() → convert to JS
    js_day = (start.weekday() + 1) % 7
    week_num = math.ceil((days_since + js_day + 1) / 7)
    buf[16] = min(week_num, 54)
    buf[17] = now.year - 1990

    # 5. Version: 1.3 for HDMI, 1.4 for DisplayPort
    is_hdmi_iface = state["iface"] == "HDMI"
    edid_minor = 3 if is_hdmi_iface else 4
    buf[18] = 1
    buf[19] = edid_minor

    # 6. Byte 20 — video input definition (digital)
    if edid_minor >= 4:
        depth_bits = COLOR_DEPTH_BITS.get(state["colorDepth"], 0b010)
        iface_bits = INTERFACE_BITS.get(state["iface"], 0)
        buf[20] = 0x80 | (depth_bits << 4) | iface_bits
    else:
        buf[20] = 0x80

    # 7. Display size (bytes 21-22)
    preferred = base_block_timings[0]
    dmm = compute_display_size_mm(preferred, state["dpi"])
    buf[21] = math.floor(dmm["hMm"] / 10 + 0.5)
    buf[22] = math.floor(dmm["vMm"] / 10 + 0.5)

    # 8. Gamma (byte 23) and features (byte 24)
    buf[23] = 120
    buf[24] = 0xea

    # 9. Chromaticity (bytes 25-34)
    chrom = BT2020_CHROMATICITY if state.get("hdr") else SRGB_CHROMATICITY
    buf[25:35] = chrom

    # 10. Established timings (bytes 35-37)
    range_timings = all_original_timings if all_original_timings else base_block_timings
    est = compute_established_timings(range_timings)
    buf[35] = est[0]
    buf[36] = est[1]
    buf[37] = est[2]

    # 11. Standard timings (bytes 38-53)
    buf[38:54] = build_standard_timings(range_timings)

    # 12. Range limits + VIC 1 handling
    range_limit_timings = list(range_timings)
    max_clock_override_khz = 0
    if extension_count > 0:
        range_limit_timings = list(range_timings) + [VIC1_TIMING]
        vic_clock = classification.max_vic_clock_khz if classification else 0
        max_clock_override_khz = max(vic_clock, max_display_id_clock_khz)

    # 13. Descriptor layout
    if len(base_block_timings) >= 2 and extension_count == 0:
        # 2 timings, no extension: DTD1, DTD2, range limits, display name
        buf[54:72] = encode_detailed_timing(preferred, dmm)
        buf[72:90] = encode_detailed_timing(base_block_timings[1], dmm)
        buf[90:108] = encode_range_limits(range_limit_timings, edid_minor, max_clock_override_khz)
        buf[108:126] = encode_display_name(state["displayName"])
    else:
        # 1 timing or >2 (with CEA extension): DTD1, range limits, display name, serial
        buf[54:72] = encode_detailed_timing(preferred, dmm)
        buf[72:90] = encode_range_limits(range_limit_timings, edid_minor, max_clock_override_khz)
        buf[90:108] = encode_display_name(state["displayName"])
        buf[108:126] = encode_serial_descriptor("Linux #0")

    # 14. Extension count (byte 126) and checksum (byte 127)
    buf[126] = extension_count
    buf[127] = compute_checksum(buf)

    return bytes(buf)
