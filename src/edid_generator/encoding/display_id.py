"""DisplayID 2.0 extension block emitter — port of JS ``displayid.mjs``.

Implements DisplayID extension block building with:
- Display Parameters Data Block (tag 0x21, 29-byte payload)
- Type VII Detailed Timing Data Block (tag 0x22, 20 bytes per timing)

Byte-for-byte parity with the JS ``buildDisplayIdExtensionBlock``,
``encodeTypeVIITiming``, ``encodeCIExy``, ``encodeDisplayParamsBlock``,
and ``detectDisplayIdAspect`` (lib/displayid.mjs).
"""

from __future__ import annotations

import math

from ..timing import compute_checksum


# ---------------------------------------------------------------------------
# detect_display_id_aspect  — JS L6–28
# ---------------------------------------------------------------------------


def detect_display_id_aspect(width, height):
    """Detect the closest DisplayID 2.0 aspect ratio code for a resolution.

    Matches the JS logic: starts with 16/9 as best, iterates all with
    strict-less-than tie-breaking (first match wins ties).

    Parameters
    ----------
    width:
        Horizontal pixel count.
    height:
        Vertical pixel count.

    Returns
    -------
    int
        Aspect ratio code (0–7).
    """
    ratio = width / height
    aspects = [
        (0x00, 1),                  # 1:1
        (0x01, 5 / 4),              # 5:4
        (0x02, 4 / 3),              # 4:3
        (0x03, 15 / 9),             # 15:9
        (0x04, 16 / 9),             # 16:9
        (0x05, 16 / 10),            # 16:10
        (0x06, 64 / 27),            # 64:27
        (0x07, 256 / 135),          # 256:135
    ]
    # Start with best = index 4 (16/9)
    best_idx = 4
    best_diff = abs(ratio - aspects[4][1])

    for i, (code, value) in enumerate(aspects):
        diff = abs(ratio - value)
        if diff < best_diff:  # strict less — first (16/9) wins ties
            best_idx = i
            best_diff = diff

    return aspects[best_idx][0]


# ---------------------------------------------------------------------------
# encode_type_vii_timing  — JS L37–85
# ---------------------------------------------------------------------------


def encode_type_vii_timing(timing, is_preferred):
    """Encode a DisplayID 2.0 Type VII Detailed Timing Descriptor (20 bytes).

    All numeric fields use "minus 1" encoding (stored = actual - 1).
    Pixel clock is 24-bit LE in 1 kHz units (stored as value - 1).
    Sync polarities are in bit 7 of the front porch high bytes.

    Parameters
    ----------
    timing:
        Dict with keys ``pixelClockKhz``, ``hActive``, ``hBlanking``,
        ``hSyncOffset``, ``hSyncPulse``, ``vActive``, ``vBlanking``,
        ``vSyncOffset``, ``vSyncPulse``, ``hsyncPol``, ``vsyncPol``.
    is_preferred:
        ``True`` if this is the preferred timing.

    Returns
    -------
    bytes
        20-byte encoded timing.
    """
    buf = bytearray(20)

    pixel_clock_khz = timing["pixelClockKhz"]
    h_active = timing["hActive"]
    h_blank = timing["hBlanking"]
    h_sync_offset = timing["hSyncOffset"]
    h_sync_pulse = timing["hSyncPulse"]
    v_active = timing["vActive"]
    v_blank = timing["vBlanking"]
    v_sync_offset = timing["vSyncOffset"]
    v_sync_pulse = timing["vSyncPulse"]
    hsync_pol = timing["hsyncPol"]
    vsync_pol = timing["vsyncPol"]

    # Clock 24-bit LE (pixelClockKhz - 1)
    clock_m1 = pixel_clock_khz - 1
    buf[0] = clock_m1 & 0xFF
    buf[1] = (clock_m1 >> 8) & 0xFF
    buf[2] = (clock_m1 >> 16) & 0xFF

    # Byte 3: preferred flag + aspect
    aspect = detect_display_id_aspect(h_active, v_active)
    buf[3] = (0x80 if is_preferred else 0x00) | (aspect & 0x0F)

    # hActive - 1 at bytes 4-5
    h_act_m1 = h_active - 1
    buf[4] = h_act_m1 & 0xFF
    buf[5] = (h_act_m1 >> 8) & 0xFF

    # hBlanking - 1 at bytes 6-7
    h_blk_m1 = h_blank - 1
    buf[6] = h_blk_m1 & 0xFF
    buf[7] = (h_blk_m1 >> 8) & 0xFF

    # hSyncOffset - 1 at byte 8, byte 9 = polarity + high bits
    h_fp_m1 = h_sync_offset - 1
    buf[8] = h_fp_m1 & 0xFF
    buf[9] = ((1 if hsync_pol else 0) << 7) | ((h_fp_m1 >> 8) & 0x7F)

    # hSyncPulse - 1 at bytes 10-11
    h_sw_m1 = h_sync_pulse - 1
    buf[10] = h_sw_m1 & 0xFF
    buf[11] = (h_sw_m1 >> 8) & 0xFF

    # vActive - 1 at bytes 12-13
    v_act_m1 = v_active - 1
    buf[12] = v_act_m1 & 0xFF
    buf[13] = (v_act_m1 >> 8) & 0xFF

    # vBlanking - 1 at bytes 14-15
    v_blk_m1 = v_blank - 1
    buf[14] = v_blk_m1 & 0xFF
    buf[15] = (v_blk_m1 >> 8) & 0xFF

    # vSyncOffset - 1 at byte 16, byte 17 = polarity + high bits
    v_fp_m1 = v_sync_offset - 1
    buf[16] = v_fp_m1 & 0xFF
    buf[17] = ((1 if vsync_pol else 0) << 7) | ((v_fp_m1 >> 8) & 0x7F)

    # vSyncPulse - 1 at bytes 18-19
    v_sw_m1 = v_sync_pulse - 1
    buf[18] = v_sw_m1 & 0xFF
    buf[19] = (v_sw_m1 >> 8) & 0xFF

    return bytes(buf)


# ---------------------------------------------------------------------------
# encode_cie_xy  — JS L92–100
# ---------------------------------------------------------------------------


def encode_cie_xy(x, y):
    """Encode a CIE chromaticity coordinate pair (x, y) as 3 bytes.

    Each coordinate is a 12-bit value: actual = stored / 4096.
    Packed as: [x_low8] [x_high4 | y_high4] [y_low8]

    NOTE: JS uses Math.round (half-up). Python round() is banker's rounding,
    so we use math.floor(val + 0.5) for half-up behavior.

    Parameters
    ----------
    x:
        X chromaticity coordinate (0–1).
    y:
        Y chromaticity coordinate (0–1).

    Returns
    -------
    list[int]
        Three-byte list [x_lo, x_hi|y_hi, y_lo].
    """
    x_val = math.floor(x * 4096 + 0.5) & 0xFFF
    y_val = math.floor(y * 4096 + 0.5) & 0xFFF
    return [
        x_val & 0xFF,
        ((x_val >> 8) & 0x0F) | ((y_val >> 4) & 0xF0),
        y_val & 0xFF,
    ]


# ---------------------------------------------------------------------------
# encode_display_params_block  — JS L121–172
# ---------------------------------------------------------------------------


def encode_display_params_block(buf, offset, display_size_mm, h_pixels, v_pixels):
    """Encode a DisplayID 2.0 Display Parameters Data Block (32 bytes).

    Tag 0x21, payload 29 bytes per DisplayID 2.0 spec.

    Parameters
    ----------
    buf:
        Bytearray (128 bytes).
    offset:
        Current write position.
    display_size_mm:
        Dict with ``hMm`` and ``vMm`` keys.
    h_pixels:
        Horizontal pixel count of preferred timing.
    v_pixels:
        Vertical pixel count of preferred timing.

    Returns
    -------
    int
        32 (header + payload).
    """
    buf[offset] = 0x21  # Tag: Display Parameters
    buf[offset + 1] = 0x00  # Revision 0
    buf[offset + 2] = 29  # Payload length

    p = offset + 3  # Payload start

    # Image size in 1/10 mm
    h_size_tenths = display_size_mm["hMm"] * 10
    v_size_tenths = display_size_mm["vMm"] * 10
    buf[p] = h_size_tenths & 0xFF
    buf[p + 1] = (h_size_tenths >> 8) & 0xFF
    buf[p + 2] = v_size_tenths & 0xFF
    buf[p + 3] = (v_size_tenths >> 8) & 0xFF

    # Native pixel count
    buf[p + 4] = h_pixels & 0xFF
    buf[p + 5] = (h_pixels >> 8) & 0xFF
    buf[p + 6] = v_pixels & 0xFF
    buf[p + 7] = (v_pixels >> 8) & 0xFF

    # Features: no audio, no deinterlacing, scan direction not defined
    buf[p + 8] = 0x00

    # sRGB chromaticity: Red(0.640,0.330) Green(0.300,0.600) Blue(0.150,0.060) White(0.3127,0.3290)
    red = encode_cie_xy(0.640, 0.330)
    green = encode_cie_xy(0.300, 0.600)
    blue = encode_cie_xy(0.150, 0.060)
    white = encode_cie_xy(0.3127, 0.3290)

    buf[p + 9] = red[0]
    buf[p + 10] = red[1]
    buf[p + 11] = red[2]
    buf[p + 12] = green[0]
    buf[p + 13] = green[1]
    buf[p + 14] = green[2]
    buf[p + 15] = blue[0]
    buf[p + 16] = blue[1]
    buf[p + 17] = blue[2]
    buf[p + 18] = white[0]
    buf[p + 19] = white[1]
    buf[p + 20] = white[2]

    # Luminance: max 300 cd/m2, 10% 400 cd/m2, min 0.5 cd/m2
    # Encoded as 16-bit unsigned in 0.01 cd/m2 units (stored LE)
    buf[p + 21] = 0x30  # 0x7530 = 30000 = 300 * 100
    buf[p + 22] = 0x75
    buf[p + 23] = 0x40  # 0x9C40 = 40000 = 400 * 100
    buf[p + 24] = 0x9C
    buf[p + 25] = 0x32  # 0x0032 = 50 = 0.5 * 100
    buf[p + 26] = 0x00

    # Native color depth: 0x26 = 8bpc RGB
    buf[p + 27] = 0x26

    # Gamma: 2.20 → (2.20 * 100) - 100 = 120
    buf[p + 28] = 120

    return 3 + 29  # header + payload


# ---------------------------------------------------------------------------
# build_display_id_extension_block  — JS L183–241
# ---------------------------------------------------------------------------


def build_display_id_extension_block(
    timings, preferred_timing, display_size_mm, is_first, extension_count=0
):
    """Build a DisplayID 2.0 extension block (128 bytes).

    Contains Display Parameters Data Block (first only) + Type VII
    Detailed Timing Data Blocks.

    Parameters
    ----------
    timings:
        List of timing dicts (up to 3 per first block, 5 per subsequent).
    preferred_timing:
        The overall preferred timing dict (used for identity comparison).
    display_size_mm:
        Dict with ``hMm`` and ``vMm`` keys, or ``None``.
    is_first:
        ``True`` for the first DisplayID block (includes display params
        and marks first timing as preferred).
    extension_count:
        Number of additional DisplayID extension blocks that follow.

    Returns
    -------
    bytes
        128-byte DisplayID extension block with valid checksums.
    """
    buf = bytearray(128)

    # EDID extension tag
    buf[0] = 0x70

    # DisplayID 2.0 header
    buf[1] = 0x20  # Version 2.0
    # buf[2] = section size — filled below
    buf[3] = 0x02 if is_first else 0x00  # Primary use case: generic display (first only)
    buf[4] = extension_count  # Number of additional DisplayID extension blocks

    offset = 5

    # Display Parameters Data Block (first DisplayID block only)
    if is_first and display_size_mm:
        h_px = preferred_timing["hActive"] if preferred_timing else 0
        v_px = preferred_timing["vActive"] if preferred_timing else 0
        offset += encode_display_params_block(buf, offset, display_size_mm, h_px, v_px)

    # Type VII data block
    max_timings = min(len(timings), 3 if is_first else 5)
    timing_payload_len = max_timings * 20

    buf[offset] = 0x22  # Tag: Type VII Detailed Timing
    buf[offset + 1] = 0x00  # Revision 0
    buf[offset + 2] = timing_payload_len
    offset += 3

    # Check if preferred timing is among our timings (identity compare)
    has_preferred = any(t is preferred_timing for t in timings)

    for i in range(max_timings):
        t = timings[i]
        # Mark preferred if it's the actual preferred, or mark first timing
        # if preferred isn't in this block
        is_preferred = (t is preferred_timing) or (not has_preferred and i == 0)
        encoded = encode_type_vii_timing(t, is_preferred)
        buf[offset:offset + 20] = encoded
        offset += 20

    # Section size: bytes from byte 5 to end of data blocks
    section_size = offset - 5
    buf[2] = section_size

    # DisplayID section checksum
    checksum_pos = section_size + 5
    did_sum = sum(buf[1:checksum_pos])
    buf[checksum_pos] = (256 - (did_sum & 0xFF)) & 0xFF

    # EDID block checksum (byte 127)
    buf[127] = compute_checksum(buf)

    return bytes(buf)
