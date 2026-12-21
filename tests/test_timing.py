# tests/test_timing.py
"""Tests for src/edid_generator/timing.py — CVT-RB v1, DTD encode,
standard/established timings, range limits, descriptors."""

import pytest
from edid_generator.timing import (
    compute_timing,
    encode_mfg_id,
    encode_detailed_timing,
    encode_standard_timing,
    build_standard_timings,
    compute_established_timings,
    encode_range_limits,
    encode_display_name,
    encode_serial_descriptor,
    compute_display_size_mm,
    compute_checksum,
)


# ---------------------------------------------------------------------------
# compute_timing  (port of cvt.mjs computeTiming)
# ---------------------------------------------------------------------------

class TestComputeTiming:

    def test_1920x1080_60_cvr_rb(self):
        """Verified against JS: computeTiming(1920, 1080, 60)."""
        t = compute_timing(1920, 1080, 60)
        assert t["pixelClockKhz"] == 138500   # CORRECTED: 147050 is VIC-16 CTA clock
        assert t["hActive"] == 1920
        assert t["hBlanking"] == 160
        assert t["hSyncOffset"] == 48
        assert t["hSyncPulse"] == 32
        assert t["vActive"] == 1080
        assert isinstance(t["vBlanking"], int)
        assert t["vSyncOffset"] == 3
        assert t["vSyncPulse"] == 5
        assert t["hsyncPol"] == 1
        assert t["vsyncPol"] == 0
        assert t["refreshRate"] == 60
        assert t["reducedBlanking"] is True

    def test_640x480_60_cvr_rb(self):
        """4:3 aspect → vsync=4."""
        t = compute_timing(640, 480, 60)
        assert t["vSyncPulse"] == 4
        assert t["hActive"] == 640
        assert t["vActive"] == 480

    def test_1920x1080_30_cvr_rb(self):
        """Lower refresh → different clock."""
        t = compute_timing(1920, 1080, 30)
        assert t["pixelClockKhz"] > 0
        assert t["vSyncPulse"] == 5  # 16:9

    def test_1680x1050_60_cvr_rb(self):
        """16:10 aspect → vsync=6."""
        t = compute_timing(1680, 1050, 60)
        assert t["vSyncPulse"] == 6


# ---------------------------------------------------------------------------
# encode_mfg_id  (port of timing.mjs encodeMfgId)
# ---------------------------------------------------------------------------

class TestEncodeMfgId:

    def test_abc(self):
        """CORRECTED: encodeMfgId('A','B','C') → [4, 67] (0x04 0x43)."""
        assert encode_mfg_id("A", "B", "C") == (4, 67)

    def test_def(self):
        # D=4, E=5, F=6 → v = 4*1024 + 5*32 + 6 = 4198 → (16, 166)
        assert encode_mfg_id("D", "E", "F") == (16, 166)

    def test_single_chars(self):
        # AAA: v = (1<<10)|(1<<5)|1 = 1057 = 0x421 → (4, 33)
        assert encode_mfg_id("A", "A", "A") == (4, 33)


# ---------------------------------------------------------------------------
# encode_detailed_timing  (port of timing.mjs encodeDetailedTiming)
# ---------------------------------------------------------------------------

class TestEncodeDetailedTiming:

    def test_basic_1080p(self):
        timing = compute_timing(1920, 1080, 60)
        size = compute_display_size_mm(timing, 96)
        buf = encode_detailed_timing(timing, size)
        assert len(buf) == 18
        # Pixel clock in 10 kHz units, little-endian
        clock_val = round(138500 / 10)  # = 13850
        assert buf[0] == clock_val & 0xFF
        assert buf[1] == (clock_val >> 8) & 0xFF
        # hActive
        assert buf[2] == 1920 & 0xFF   # 0x00
        assert buf[3] == 160            # hBlanking
        # hActive>>8 & 0x0f << 4 | hBlanking>>8 & 0x0f
        assert buf[4] == ((1920 >> 8) & 0x0F) << 4 | ((160 >> 8) & 0x0F)
        # vActive
        assert buf[5] == 1080 & 0xFF
        assert buf[6] == 31  # vBlanking
        # vSyncOffset | vSyncPulse in byte 10
        assert buf[10] == (3 << 4) | 5  # vSyncOffset=3, vSyncPulse=5
        # Features byte: non-interlaced (bit7=0, bit6=0), vsyncPol<<2 | hsyncPol<<1
        assert buf[17] == 0x18 | (0 << 2) | (1 << 1)  # = 0x1A

    def test_clock_too_high_raises(self):
        timing = {
            "pixelClockKhz": 700000,
            "hActive": 1920,
            "hBlanking": 160,
            "hSyncOffset": 48,
            "hSyncPulse": 32,
            "vActive": 1080,
            "vBlanking": 31,
            "vSyncOffset": 3,
            "vSyncPulse": 5,
            "hsyncPol": 1,
            "vsyncPol": 0,
            "refreshRate": 60,
            "reducedBlanking": True,
        }
        with pytest.raises(
            Exception,
            match=r"Pixel clock 700.0 MHz exceeds EDID DTD limit of 655.35 MHz",
        ):
            encode_detailed_timing(timing, {"hMm": 508, "vMm": 286})

    def test_clock_boundary_65535(self):
        """65535 * 10 = 655350 kHz = 655.35 MHz — should be valid."""
        timing = {
            "pixelClockKhz": 655350,
            "hActive": 1920,
            "hBlanking": 160,
            "hSyncOffset": 48,
            "hSyncPulse": 32,
            "vActive": 1080,
            "vBlanking": 31,
            "vSyncOffset": 3,
            "vSyncPulse": 5,
            "hsyncPol": 1,
            "vsyncPol": 0,
            "refreshRate": 60,
            "reducedBlanking": True,
        }
        buf = encode_detailed_timing(timing, {"hMm": 508, "vMm": 286})
        assert len(buf) == 18

    def test_clock_half_up_rounding(self):
        """25145 kHz → 2514.5 → must round UP to 2515 (JS Math.round).
        Python round() is banker's rounding (2514), so math.floor(x+0.5) is used.
        Expected bytes: 0xd3 0x09 (2515 little-endian)."""
        timing = {
            "pixelClockKhz": 25145,
            "hActive": 640,
            "hBlanking": 160,
            "hSyncOffset": 16,
            "hSyncPulse": 96,
            "vActive": 480,
            "vBlanking": 45,
            "vSyncOffset": 10,
            "vSyncPulse": 2,
            "hsyncPol": 0,
            "vsyncPol": 0,
            "refreshRate": 60,
            "reducedBlanking": True,
        }
        buf = encode_detailed_timing(timing, {"hMm": 508, "vMm": 286})
        # 2515 = 0x09D3 → little-endian bytes: 0xD3 0x09
        assert buf[0] == 0xD3
        assert buf[1] == 0x09


# ---------------------------------------------------------------------------
# encode_standard_timing  (port of timing.mjs encodeStandardTiming)
# ---------------------------------------------------------------------------

class TestEncodeStandardTiming:

    def test_1920x1080_60(self):
        """16:9 → yByte bit6-7 = 0b11 = 3; refresh=60 → yByte bit0-5 = 0."""
        buf = encode_standard_timing(1920, 1080, 60)
        assert buf is not None
        assert buf == bytes([209, 192])  # 0xD1 0xC0

    def test_240x480_60_returns_none(self):
        """hActive < 256 → None."""
        assert encode_standard_timing(240, 480, 60) is None

    def test_1680x1050_60(self):
        """16:10 aspect code 0 → xByte=179, yByte=0."""
        buf = encode_standard_timing(1680, 1050, 60)
        assert buf is not None
        assert buf == bytes([179, 0])  # 0xB3 0x00

    def test_refresh_out_of_range(self):
        assert encode_standard_timing(1920, 1080, 59) is None
        assert encode_standard_timing(1920, 1080, 124) is None

    def test_h_not_multiple_of_8(self):
        assert encode_standard_timing(1929, 1080, 60) is None

    def test_h_over_2288(self):
        assert encode_standard_timing(2300, 1080, 60) is None


# ---------------------------------------------------------------------------
# build_standard_timings  (port of timing.mjs buildStandardTimings)
# ---------------------------------------------------------------------------

class TestBuildStandardTimings:

    def test_empty(self):
        buf = build_standard_timings([])
        assert len(buf) == 16
        assert buf == bytes([0x01] * 16)

    def test_two_timings(self):
        timings = [
            {"hActive": 1920, "vActive": 1080, "refreshRate": 60},
            {"hActive": 1280, "vActive": 720, "refreshRate": 60},
        ]
        buf = build_standard_timings(timings)
        assert len(buf) == 16
        # First entry
        first = encode_standard_timing(1920, 1080, 60)
        assert buf[0:2] == first
        # Second entry
        second = encode_standard_timing(1280, 720, 60)
        if second is not None:
            assert buf[2:4] == second

    def test_max_8_slots(self):
        timings = [
            {"hActive": 800, "vActive": 600, "refreshRate": 60 + i}
            for i in range(10)
        ]
        buf = build_standard_timings(timings)
        assert len(buf) == 16


# ---------------------------------------------------------------------------
# compute_established_timings  (port of timing.mjs computeEstablishedTimings)
# ---------------------------------------------------------------------------

class TestComputeEstablishedTimings:

    def test_vic1_640x480_60(self):
        timings = [{"hActive": 640, "vActive": 480, "refreshRate": 60}]
        result = compute_established_timings(timings)
        assert len(result) == 3
        # byte 0, bit 5 → 0x20
        assert result[0] == 0x20
        assert result[1] == 0
        assert result[2] == 0

    def test_multiple_established(self):
        timings = [
            {"hActive": 640, "vActive": 480, "refreshRate": 60},
            {"hActive": 800, "vActive": 600, "refreshRate": 60},
        ]
        result = compute_established_timings(timings)
        assert len(result) == 3
        assert result[0] & 0x20  # VIC1 bit 5
        assert result[0] & 0x01  # 800x600@60 bit 0

    def test_non_established(self):
        timings = [{"hActive": 1920, "vActive": 1080, "refreshRate": 60}]
        result = compute_established_timings(timings)
        assert result == [0, 0, 0]


# ---------------------------------------------------------------------------
# encode_range_limits  (port of timing.mjs encodeRangeLimits)
# ---------------------------------------------------------------------------

class TestEncodeRangeLimits:

    def test_edid_1_3_vic1_plus_cta_1080p(self):
        """VIC1 (25175kHz, hBlanking=160) + VIC16/CTA-1080p (148500kHz, hBlanking=280).
        CORRECTED: minH=30 (NOT 31), maxH=69.
        EDID 1.3: byte4=0x00, byte10=0x00."""
        vic1 = {
            "pixelClockKhz": 25175,
            "hActive": 640,
            "hBlanking": 160,
            "hSyncOffset": 16,
            "hSyncPulse": 96,
            "vActive": 480,
            "vBlanking": 45,
            "vSyncOffset": 10,
            "vSyncPulse": 2,
            "hsyncPol": 0,
            "vsyncPol": 0,
            "refreshRate": 60,
            "reducedBlanking": True,
        }
        cta_1080p = {
            "pixelClockKhz": 148500,
            "hActive": 1920,
            "hBlanking": 280,
            "hSyncOffset": 88,
            "hSyncPulse": 44,
            "vActive": 1080,
            "vBlanking": 45,
            "vSyncOffset": 4,
            "vSyncPulse": 5,
            "hsyncPol": 1,
            "vsyncPol": 1,
            "refreshRate": 60,
            "reducedBlanking": True,
        }
        buf = encode_range_limits([vic1, cta_1080p], 3)
        assert buf[0] == 0
        assert buf[1] == 0
        assert buf[2] == 0
        assert buf[3] == 0xFD
        assert buf[4] == 0x00  # EDID 1.3: no rate offset flags
        assert buf[5] == 59   # minV = floor(60)-1
        assert buf[6] == 61   # maxV = ceil(60)+1
        assert buf[7] == 30   # minH (CORRECTED: NOT 31)
        assert buf[8] == 69   # maxH (CORRECTED: NOT 68)
        assert buf[9] == 16   # max pixel clock (10MHz units)
        assert buf[10] == 0x00  # Default GTF
        assert buf[11] == 0x0A
        assert buf[12:18] == bytes([0x20] * 6)

    def test_edid_1_4_vic1_plus_cta_1080p(self):
        """Same set, EDID 1.4 → byte4=0x00, byte10=0x01."""
        vic1 = {
            "pixelClockKhz": 25200,
            "hActive": 640,
            "hBlanking": 160,
            "hSyncOffset": 48,
            "hSyncPulse": 32,
            "vActive": 480,
            "vBlanking": 31,
            "vSyncOffset": 3,
            "vSyncPulse": 4,
            "hsyncPol": 1,
            "vsyncPol": 0,
            "refreshRate": 60,
            "reducedBlanking": True,
        }
        cta_1080p = {
            "pixelClockKhz": 148500,
            "hActive": 1920,
            "hBlanking": 160,
            "hSyncOffset": 48,
            "hSyncPulse": 32,
            "vActive": 1080,
            "vBlanking": 31,
            "vSyncOffset": 3,
            "vSyncPulse": 5,
            "hsyncPol": 1,
            "vsyncPol": 0,
            "refreshRate": 60,
            "reducedBlanking": True,
        }
        buf = encode_range_limits([vic1, cta_1080p], 4)
        assert buf[4] == 0x00
        assert buf[9] == 16
        assert buf[10] == 0x01  # Range limits only

    def test_cvr_1080p_yields_maxH_68(self):
        """CVT-RB 1080p (138500kHz) → maxH=68 (different from CTA-1080p)."""
        cvr_1080p = {
            "pixelClockKhz": 138500,
            "hActive": 1920,
            "hBlanking": 160,
            "hSyncOffset": 48,
            "hSyncPulse": 32,
            "vActive": 1080,
            "vBlanking": 31,
            "vSyncOffset": 3,
            "vSyncPulse": 5,
            "hsyncPol": 1,
            "vsyncPol": 0,
            "refreshRate": 60,
            "reducedBlanking": True,
        }
        buf = encode_range_limits([cvr_1080p], 3)
        # maxH should be 68 with CVT clock (lower hFreq → lower maxH)
        assert buf[8] == 68

    def test_header_tag(self):
        """Tag byte 3 is always 0xFD."""
        t = compute_timing(1920, 1080, 60)
        buf = encode_range_limits([t], 3)
        assert buf[3] == 0xFD


# ---------------------------------------------------------------------------
# encode_display_name  (port of timing.mjs encodeDisplayName)
# ---------------------------------------------------------------------------

class TestEncodeDisplayName:

    def test_custom(self):
        buf = encode_display_name("Custom")
        assert buf[0] == 0
        assert buf[1] == 0
        assert buf[2] == 0
        assert buf[3] == 0xFC  # Display name tag
        assert buf[4] == 0
        # "Custom" starts at byte 5
        assert buf[5:11] == b"Custom"
        assert buf[11] == 0x0A  # newline terminator
        assert buf[12:18] == bytes([0x20] * 6)

    def test_long_name_truncated(self):
        buf = encode_display_name("A" * 20)
        assert buf[5:18] == (b"A" * 13)

    def test_single_char(self):
        buf = encode_display_name("X")
        assert buf[5] == ord("X")
        assert buf[6] == 0x0A
        assert buf[7:18] == bytes([0x20] * 11)

    def test_non_ascii_replaced_with_question_mark(self):
        """Non-ASCII chars (> 0x7F) are replaced with 0x3F ('?'), per JS parity."""
        # Cyrillic 'Тест' — all chars > 0x7F
        buf = encode_display_name("Тест")
        for i in range(4):
            assert buf[5 + i] == 0x3F, f"Byte {5+i} should be 0x3F, got {buf[5+i]}"
        # Terminator at position 9
        assert buf[9] == 0x0A
        # Padding
        assert buf[10:18] == bytes([0x20] * 8)

    def test_mixed_ascii_non_ascii(self):
        """Mixed ASCII + non-ASCII: ASCII passes through, non-ASCII becomes '?'."""
        buf = encode_display_name("A\u0410B")  # 'A' + Cyrillic 'A' + 'B'
        assert buf[5] == ord("A")              # ASCII passes through
        assert buf[6] == 0x3F                  # non-ASCII → '?'
        assert buf[7] == ord("B")              # ASCII passes through
        assert buf[8] == 0x0A                  # terminator

    def test_max_7f_boundary(self):
        """Char 0x7F (DEL) is allowed; 0x80 is replaced."""
        buf_del = encode_display_name("\x7f")
        assert buf_del[5] == 0x7F
        assert buf_del[6] == 0x0A
        buf_del_plus = encode_display_name("\x80")
        assert buf_del_plus[5] == 0x3F
        assert buf_del_plus[6] == 0x0A


# ---------------------------------------------------------------------------
# encode_serial_descriptor  (port of timing.mjs encodeSerialDescriptor)
# ---------------------------------------------------------------------------

class TestEncodeSerialDescriptor:

    def test_basic(self):
        buf = encode_serial_descriptor("12345")
        assert buf[0] == 0
        assert buf[1] == 0
        assert buf[2] == 0
        assert buf[3] == 0xFF  # Serial number tag
        assert buf[4] == 0
        assert buf[5:10] == b"12345"
        assert buf[10] == 0x0A

    def test_numeric_serial(self):
        buf = encode_serial_descriptor(12345)
        assert buf[3] == 0xFF

    def test_long_serial_truncated(self):
        buf = encode_serial_descriptor("A" * 20)
        assert buf[5:18] == (b"A" * 13)

    def test_non_ascii_replaced_with_question_mark(self):
        """Non-ASCII serial numbers: chars > 0x7F replaced with 0x3F ('?')."""
        buf = encode_serial_descriptor("\u0410\u0411\u0412")  # Cyrillic
        for i in range(3):
            assert buf[5 + i] == 0x3F, f"Byte {5+i} should be 0x3F, got {buf[5+i]}"
        assert buf[8] == 0x0A
        assert buf[9:18] == bytes([0x20] * 9)

    def test_mixed_ascii_non_ascii_serial(self):
        """Mixed ASCII + non-ASCII serial."""
        buf = encode_serial_descriptor("SN\u0410")
        assert buf[5] == ord("S")
        assert buf[6] == ord("N")
        assert buf[7] == 0x3F
        assert buf[8] == 0x0A


# ---------------------------------------------------------------------------
# compute_display_size_mm  (port of timing.mjs computeDisplaySizeMm)
# ---------------------------------------------------------------------------

class TestComputeDisplaySizeMm:

    def test_1080p_96_dpi(self):
        timing = {"hActive": 1920, "vActive": 1080}
        result = compute_display_size_mm(timing, 96)
        # hMm = round(1920 * 25.4 / 96) = round(508.0) = 508
        # vMm = round(1080 * 25.4 / 96) = round(286.125) = 286
        assert result == {"hMm": 508, "vMm": 286}

    def test_720p_100_dpi(self):
        timing = {"hActive": 1280, "vActive": 720}
        result = compute_display_size_mm(timing, 100)
        assert result["hMm"] == round(1280 * 25.4 / 100)
        assert result["vMm"] == round(720 * 25.4 / 100)


# ---------------------------------------------------------------------------
# compute_checksum  (port of timing.mjs computeChecksum)
# ---------------------------------------------------------------------------

class TestComputeChecksum:

    def test_all_zeros(self):
        """All 128 bytes = 0 → checksum = 0."""
        block = bytes(128)
        assert compute_checksum(block) == 0

    def test_one_zero_byte(self):
        """127 bytes = 0, byte 0 = 1 → checksum = 0xFF."""
        block = bytearray(128)
        block[0] = 1
        assert compute_checksum(block) == 0xFF

    def test_sum_mod_256(self):
        """After adding checksum, sum of all 128 bytes ≡ 0 mod 256."""
        block = bytearray(128)
        for i in range(127):
            block[i] = i & 0xFF
        cs = compute_checksum(block)
        block[127] = cs
        assert sum(block) % 256 == 0

    def test_edid_block_1(self):
        """Typical EDID block 1 sum = 0 mod 256."""
        # This is a well-known EDID block 1 (monitor descriptor)
        block = bytes([
            0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
            0x00, 0x10, 0x1C, 0x6B, 0x54, 0x72, 0x56, 0x6B,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x17, 0x01, 0x03, 0xA0, 0x0D, 0x24, 0x78, 0xEA,
            0x2E, 0x20, 0xAE, 0x48, 0x4D, 0x83, 0x6B, 0x00,
            0x00, 0x00, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01,
            0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01,
            0x01, 0x01, 0x01, 0x01, 0x30, 0x30, 0x30, 0xF0,
            0x00, 0x00, 0x00, 0x18, 0x8C, 0x0A, 0xD0, 0x8A,
            0x20, 0xE0, 0x2D, 0x10, 0x10, 0x3E, 0x96, 0x00,
            0x00, 0x00, 0x18, 0x00, 0x00, 0x00, 0xFD, 0x00,
            0x3B, 0x3D, 0x48, 0x48, 0x00, 0x0A, 0x20, 0x20,
            0x20, 0x20, 0x20, 0x20, 0x00, 0x00, 0x00, 0xFC,
            0x00, 0x53, 0x61, 0x6D, 0x73, 0x75, 0x6E, 0x67,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        ])
        cs = compute_checksum(block)
        block127 = bytearray(block)
        block127[127] = cs
        assert sum(block127) % 256 == 0
