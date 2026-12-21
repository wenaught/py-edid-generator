"""CVT-RB v1 timing calculator and EDID descriptor encoders.

Computes CVT Reduced Blanking v1 timing parameters and encodes EDID
descriptors (DTD, range limits, display name, serial, checksum).
"""

import math

from edid_generator.constants import ESTABLISHED_TIMINGS_MAP

# CVT-RB v1 constants
RB_H_BLANK = 160      # Fixed horizontal blanking (pixels)
RB_H_SYNC = 32        # Horizontal sync pulse width
RB_H_FRONT = 48       # Horizontal front porch
RB_V_FRONT = 3        # Vertical front porch (lines)
RB_MIN_V_BLANK_US = 460.0   # Minimum vertical blanking period (μs)
RB_MIN_V_BACK = 6     # Minimum vertical back porch (lines)
CLOCK_STEP_KHZ = 250  # Pixel clock granularity (kHz)


# ---------------------------------------------------------------------------
# compute_vsync
# ---------------------------------------------------------------------------
def compute_vsync(width, height):
    """Determine vertical sync pulse width based on aspect ratio.

    :param width: Horizontal active pixels.
    :param height: Vertical active lines.
    :returns: Vertical sync pulse width in lines.
    :rtype: int
    """
    r = width / height
    if abs(r - 4 / 3) < 0.02:
        return 4
    if abs(r - 16 / 9) < 0.02:
        return 5
    if abs(r - 16 / 10) < 0.02:
        return 6
    if abs(r - 5 / 4) < 0.02:
        return 7
    if abs(r - 15 / 9) < 0.02:
        return 7
    return 10


# ---------------------------------------------------------------------------
# compute_timing
# ---------------------------------------------------------------------------
def compute_timing(width, height, refresh_rate):
    """Compute CVT Reduced Blanking v1 timing parameters.

    :param width: Horizontal active pixels.
    :param height: Vertical active lines.
    :param refresh_rate: Refresh rate in Hz.
    :returns: Timing dictionary with pixel clock and blanking parameters.
    :rtype: dict
    """
    h_total = width + RB_H_BLANK
    v_sync = compute_vsync(width, height)

    # Estimate horizontal period (μs per line)
    h_period_us = (1e6 / refresh_rate - RB_MIN_V_BLANK_US) / (height + RB_V_FRONT)

    # Vertical blanking lines
    vbi_lines = math.floor(RB_MIN_V_BLANK_US / h_period_us) + 1
    min_vbi = RB_V_FRONT + v_sync + RB_MIN_V_BACK
    act_vbi = max(vbi_lines, min_vbi)

    v_total = height + act_vbi

    # Pixel clock rounded down to nearest step
    raw_clock_khz = refresh_rate * v_total * h_total / 1000
    pixel_clock_khz = math.floor(raw_clock_khz / CLOCK_STEP_KHZ) * CLOCK_STEP_KHZ

    return {
        "pixelClockKhz": pixel_clock_khz,
        "hActive": width,
        "hBlanking": RB_H_BLANK,
        "hSyncOffset": RB_H_FRONT,
        "hSyncPulse": RB_H_SYNC,
        "vActive": height,
        "vBlanking": act_vbi,
        "vSyncOffset": RB_V_FRONT,
        "vSyncPulse": v_sync,
        "hsyncPol": 1,
        "vsyncPol": 0,
        "refreshRate": refresh_rate,
        "reducedBlanking": True,
    }


# ---------------------------------------------------------------------------
# encode_mfg_id
# ---------------------------------------------------------------------------
def encode_mfg_id(c1, c2, c3):
    """Encode a manufacturer ID from 3 uppercase letters into big-endian tuple.

    :param c1: First letter.
    :param c2: Second letter.
    :param c3: Third letter.
    :returns: Big-endian encoded manufacturer ID as a 2-tuple of bytes.
    :rtype: tuple[int, int]
    """
    v = ((ord(c1) - 0x40) & 0x1f) << 10 \
      | ((ord(c2) - 0x40) & 0x1f) << 5 \
      | ((ord(c3) - 0x40) & 0x1f)
    return ((v >> 8) & 0xff, v & 0xff)


# ---------------------------------------------------------------------------
# encode_detailed_timing
# ---------------------------------------------------------------------------
def encode_detailed_timing(timing, display_size_mm):
    """Encode a detailed timing descriptor (18 bytes).

    :param timing: Timing dictionary produced by :func:`compute_timing`.
    :param display_size_mm: Dict with ``hMm`` and ``vMm`` keys (physical size in mm).
    :returns: 18-byte encoded DTD descriptor.
    :rtype: bytes
    :raises ValueError: If the pixel clock exceeds the EDID DTD limit of 655.35 MHz.
    """
    buf = bytearray(18)
    t = timing
    d = display_size_mm

    clock_val = math.floor(t["pixelClockKhz"] / 10 + 0.5)
    if clock_val > 65535:
        clock_mhz = t["pixelClockKhz"] / 1000
        raise ValueError(
            f"Pixel clock {clock_mhz:.1f} MHz exceeds EDID DTD limit of 655.35 MHz "
            f"({t['hActive']}x{t['vActive']}@{t['refreshRate']}Hz)"
        )

    buf[0] = clock_val & 0xFF
    buf[1] = (clock_val >> 8) & 0xFF

    buf[2] = t["hActive"] & 0xFF
    buf[3] = t["hBlanking"] & 0xFF
    buf[4] = ((t["hActive"] >> 8) & 0x0F) << 4 | ((t["hBlanking"] >> 8) & 0x0F)

    buf[5] = t["vActive"] & 0xFF
    buf[6] = t["vBlanking"] & 0xFF
    buf[7] = ((t["vActive"] >> 8) & 0x0F) << 4 | ((t["vBlanking"] >> 8) & 0x0F)

    buf[8] = t["hSyncOffset"] & 0xFF
    buf[9] = t["hSyncPulse"] & 0xFF
    buf[10] = ((t["vSyncOffset"] & 0x0F) << 4) | (t["vSyncPulse"] & 0x0F)
    buf[11] = ((t["hSyncOffset"] >> 8) & 0x03) << 6 \
            | ((t["hSyncPulse"] >> 8) & 0x03) << 4 \
            | ((t["vSyncOffset"] >> 4) & 0x03) << 2 \
            | ((t["vSyncPulse"] >> 4) & 0x03)

    buf[12] = d["hMm"] & 0xFF
    buf[13] = d["vMm"] & 0xFF
    buf[14] = ((d["hMm"] >> 8) & 0x0F) << 4 | ((d["vMm"] >> 8) & 0x0F)

    buf[15] = 0
    buf[16] = 0

    buf[17] = 0x18 | ((1 if t["vsyncPol"] else 0) << 2) | ((1 if t["hsyncPol"] else 0) << 1)

    return bytes(buf)


# ---------------------------------------------------------------------------
# detect_aspect_ratio
# ---------------------------------------------------------------------------
def detect_aspect_ratio(w, h):
    """Detect the closest standard EDID aspect ratio code for a resolution.

    :param w: Horizontal active pixels.
    :param h: Vertical active lines.
    :returns: Aspect ratio code (0=16:10, 1=4:3, 2=5:4, 3=16:9).
    :rtype: int
    """
    ratio = w / h
    aspect_ratios = [
        (0b00, 16 / 10),
        (0b01, 4 / 3),
        (0b10, 5 / 4),
        (0b11, 16 / 9),
    ]
    best_code = aspect_ratios[0][0]
    best_diff = abs(ratio - aspect_ratios[0][1])
    for code, val in aspect_ratios[1:]:
        diff = abs(ratio - val)
        if diff < best_diff:
            best_code = code
            best_diff = diff
    return best_code


# ---------------------------------------------------------------------------
# encode_standard_timing
# ---------------------------------------------------------------------------
def encode_standard_timing(h_active, v_active, refresh_rate):
    """Encode a standard timing entry (2 bytes).

    :param h_active: Horizontal active pixels (must be 256–2288, multiple of 8).
    :param v_active: Vertical active lines.
    :param refresh_rate: Refresh rate in Hz (must be 60–123).
    :returns: 2-byte encoded standard timing, or ``None`` if invalid.
    :rtype: bytes or None
    """
    if h_active < 256 or h_active > 2288 or h_active % 8 != 0:
        return None
    if refresh_rate < 60 or refresh_rate > 123:
        return None

    aspect_code = detect_aspect_ratio(h_active, v_active)
    x_byte = (h_active // 8) - 31
    y_byte = (aspect_code << 6) | (refresh_rate - 60)

    return bytes([x_byte, y_byte])


# ---------------------------------------------------------------------------
# build_standard_timings
# ---------------------------------------------------------------------------
def build_standard_timings(timings):
    """Build the 16-byte standard timings area (up to 8 entries).

    :param timings: List of timing dictionaries.
    :returns: 16-byte buffer with standard timing entries (unused entries are 0x01).
    :rtype: bytes
    """
    buf = bytearray(16)
    buf[:] = [0x01] * 16
    idx = 0

    for t in timings:
        if idx >= 8:
            break
        encoded = encode_standard_timing(t["hActive"], t["vActive"], t["refreshRate"])
        if encoded is not None:
            buf[idx * 2] = encoded[0]
            buf[idx * 2 + 1] = encoded[1]
            idx += 1

    return bytes(buf)


# ---------------------------------------------------------------------------
# compute_established_timings
# ---------------------------------------------------------------------------
def compute_established_timings(timings):
    """Compute established timings bitmap (3 bytes) from the list of timings.

    :param timings: List of timing dictionaries.
    :returns: 3-element list of bytes for the established timings bitmap.
    :rtype: list[int]
    """
    bytelist = [0, 0, 0]

    for t in timings:
        for est in ESTABLISHED_TIMINGS_MAP:
            if (t["hActive"] == est["width"]
                    and t["vActive"] == est["height"]
                    and t["refreshRate"] == est["rate"]):
                bytelist[est["byte"]] |= (1 << est["bit"])

    return bytelist


# ---------------------------------------------------------------------------
# encode_range_limits
# ---------------------------------------------------------------------------
def encode_range_limits(all_timings, edid_minor_version, max_vic_clock_khz=0):
    """Encode a monitor range limits descriptor (18 bytes, tag 0xFD).

    :param all_timings: List of timing dictionaries.
    :param edid_minor_version: EDID minor version (3 for HDMI, 4 for DisplayPort).
    :param max_vic_clock_khz: Maximum VIC clock in kHz (default 0).
    :returns: 18-byte encoded range limits descriptor.
    :rtype: bytes
    """
    buf = bytearray(18)

    min_vfreq = float('inf')
    max_vfreq = 0
    min_hfreq = float('inf')
    max_hfreq = 0
    max_pixel_clock = max_vic_clock_khz

    for t in all_timings:
        v_freq = t["refreshRate"]
        h_total = t["hActive"] + t["hBlanking"]
        h_freq_khz = t["pixelClockKhz"] / h_total

        min_vfreq = min(min_vfreq, v_freq)
        max_vfreq = max(max_vfreq, v_freq)
        min_hfreq = min(min_hfreq, h_freq_khz)
        max_hfreq = max(max_hfreq, h_freq_khz)
        max_pixel_clock = max(max_pixel_clock, t["pixelClockKhz"])

    buf[0] = 0
    buf[1] = 0
    buf[2] = 0
    buf[3] = 0xFD

    min_v = max(1, math.floor(min_vfreq) - 1) & 0xFF
    max_v = min(510, math.ceil(max_vfreq) + 1)
    min_h = max(1, math.floor(min_hfreq) - 1) & 0xFF
    max_h = min(510, math.ceil(max_hfreq) + 1)

    if edid_minor_version >= 4:
        byte4 = 0
        if max_v > 255:
            byte4 |= 0x02
            max_v -= 255
        if max_h > 255:
            byte4 |= 0x08
            max_h -= 255
        buf[4] = byte4
    else:
        buf[4] = 0x00
        max_v = min(max_v, 255)
        max_h = min(max_h, 255)

    buf[5] = min_v
    buf[6] = max_v
    buf[7] = min_h
    buf[8] = max_h
    buf[9] = min(255, math.ceil(max_pixel_clock / 10000) + 1)

    if edid_minor_version >= 4:
        buf[10] = 0x01
    else:
        buf[10] = 0x00

    buf[11] = 0x0A
    for i in range(12, 18):
        buf[i] = 0x20

    return bytes(buf)


# ---------------------------------------------------------------------------
# encode_display_name
# ---------------------------------------------------------------------------
def encode_display_name(name):
    """Encode a display name descriptor (18 bytes, tag 0xFC).

    :param name: Display name string (max 13 characters).
    :returns: 18-byte encoded display name descriptor.
    :rtype: bytes
    """
    buf = bytearray(18)
    buf[0] = 0
    buf[1] = 0
    buf[2] = 0
    buf[3] = 0xFC
    buf[4] = 0

    name_str = name[:13]
    for i, ch in enumerate(name_str):
        c = ord(ch)
        buf[5 + i] = c if c <= 0x7F else 0x3F
    end_pos = 5 + min(len(name_str), 13)
    if end_pos < 18:
        buf[end_pos] = 0x0A
    for i in range(end_pos + 1, 18):
        buf[i] = 0x20

    return bytes(buf)


# ---------------------------------------------------------------------------
# encode_serial_descriptor
# ---------------------------------------------------------------------------
def encode_serial_descriptor(serial):
    """Encode a serial number descriptor (18 bytes, tag 0xFF).

    :param serial: Serial number (converted to string, max 13 characters).
    :returns: 18-byte encoded serial descriptor.
    :rtype: bytes
    """
    buf = bytearray(18)
    buf[0] = 0
    buf[1] = 0
    buf[2] = 0
    buf[3] = 0xFF
    buf[4] = 0

    serial_str = str(serial)[:13]
    for i, ch in enumerate(serial_str):
        c = ord(ch)
        buf[5 + i] = c if c <= 0x7F else 0x3F
    end_pos = 5 + min(len(serial_str), 13)
    if end_pos < 18:
        buf[end_pos] = 0x0A
    for i in range(end_pos + 1, 18):
        buf[i] = 0x20

    return bytes(buf)


# ---------------------------------------------------------------------------
# compute_display_size_mm
# ---------------------------------------------------------------------------
def compute_display_size_mm(preferred_timing, dpi):
    """Compute display physical size in mm from preferred resolution and DPI.

    :param preferred_timing: Timing dictionary with ``hActive`` and ``vActive`` keys.
    :param dpi: Dots per inch.
    :returns: Dict with ``hMm`` and ``vMm`` keys (size in millimetres).
    :rtype: dict
    """
    return {
        "hMm": math.floor((preferred_timing["hActive"] * 25.4) / dpi + 0.5),
        "vMm": math.floor((preferred_timing["vActive"] * 25.4) / dpi + 0.5),
    }


# ---------------------------------------------------------------------------
# compute_checksum
# ---------------------------------------------------------------------------
def compute_checksum(block):
    """Compute EDID block checksum.

    The sum of all 128 bytes must equal 0 modulo 256.

    :param block: 128-byte block (bytearray or bytes).
    :returns: Checksum byte value (0–255).
    :rtype: int
    """
    s = 0
    for i in range(127):
        s += block[i]
    return (256 - (s & 0xFF)) & 0xFF
