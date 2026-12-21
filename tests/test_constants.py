# tests/test_constants.py
"""Tests for src/edid_generator/constants.py — VIC registry, audio configs,
FRL levels, chromaticity, rates, and established timings map."""

from edid_generator.constants import (
    MAX_SVD_VICS,
    REFRESH_RATE_PRESETS,
    ESTABLISHED_TIMINGS_MAP,
    SRGB_CHROMATICITY,
    BT2020_CHROMATICITY,
    COLOR_DEPTH_BITS,
    INTERFACE_BITS,
    AUDIO_CONFIGS,
    VIC_TABLE,
    VIC_STANDARD_TIMINGS,
    FRL_LEVELS,
    VIC_RESOLUTION_LABELS,
    find_matching_vics,
    get_vic_resolutions,
    get_vic_rates_for_resolution,
)


# ---------------------------------------------------------------------------
# find_matching_vics
# ---------------------------------------------------------------------------

class TestFindMatchingVics:

    def test_1080p60_yields_vic16(self):
        assert find_matching_vics(1920, 1080, 60) == [16]

    def test_1080p120_yields_vic63(self):
        assert find_matching_vics(1920, 1080, 120) == [63]

    def test_4k60_yields_vic97(self):
        assert find_matching_vics(3840, 2160, 60) == [97]

    def test_3440x1440_no_match(self):
        assert find_matching_vics(3440, 1440, 60) == []

    def test_1080p50_yields_vic31(self):
        assert find_matching_vics(1920, 1080, 50) == [31]

    def test_1080p24_yields_vic32(self):
        assert find_matching_vics(1920, 1080, 24) == [32]

    def test_1080p30_yields_vic34(self):
        assert find_matching_vics(1920, 1080, 30) == [34]

    def test_4k120_yields_vic118(self):
        assert find_matching_vics(3840, 2160, 120) == [118]

    def test_4k48_yields_vic114(self):
        assert find_matching_vics(3840, 2160, 48) == [114]

    def test_4096x2160_60_yields_vic102(self):
        assert find_matching_vics(4096, 2160, 60) == [102]

    def test_5120x2160_60_yields_vic126(self):
        assert find_matching_vics(5120, 2160, 60) == [126]

    def test_8k60_yields_vic199(self):
        assert find_matching_vics(7680, 4320, 60) == [199]

    def test_8k120_yields_vic201(self):
        assert find_matching_vics(7680, 4320, 120) == [201]

    def test_dce_4096x2160_120_yields_vic219(self):
        assert find_matching_vics(4096, 2160, 120) == [219]

    def test_math_round_rate(self):
        """JS does Math.round(refreshRate) before matching."""
        # 30.4 → 30, should match 1080p30
        assert find_matching_vics(1920, 1080, 30.4) == [34]
        # 29.6 → 30, should match 1080p30
        assert find_matching_vics(1920, 1080, 29.6) == [34]


# ---------------------------------------------------------------------------
# VIC_TABLE and VIC_STANDARD_TIMINGS key sets
# ---------------------------------------------------------------------------

class TestVicTablesKeySets:

    def test_key_sets_equal(self):
        vic_keys = set(VIC_TABLE.keys())
        std_keys = set(VIC_STANDARD_TIMINGS.keys())
        assert vic_keys == std_keys

    def test_key_count(self):
        assert len(VIC_TABLE) == len(VIC_STANDARD_TIMINGS)
        assert len(VIC_TABLE) == 45

    def test_key_16_present(self):
        assert 16 in VIC_TABLE
        assert 16 in VIC_STANDARD_TIMINGS

    def test_key_97_present(self):
        assert 97 in VIC_TABLE
        assert 97 in VIC_STANDARD_TIMINGS

    def test_key_199_present(self):
        assert 199 in VIC_TABLE
        assert 199 in VIC_STANDARD_TIMINGS


# ---------------------------------------------------------------------------
# get_vic_resolutions
# ---------------------------------------------------------------------------

class TestGetVicResolutions:

    def test_includes_9_labeled_resolutions(self):
        resolutions = get_vic_resolutions()
        labels = {r["label"] for r in resolutions}
        assert "640x480 (VGA, 4:3)" in labels
        assert "720x480 (NTSC, 4:3)" in labels
        assert "720x576 (PAL, 4:3)" in labels
        assert "1280x720 (HD, 16:9)" in labels
        assert "1920x1080 (FHD, 16:9)" in labels
        assert "3840x2160 (4K UHD, 16:9)" in labels
        assert "4096x2160 (DCI 4K, ~17:9)" in labels
        assert "5120x2160 (5K UW, ~21:9)" in labels
        assert "7680x4320 (8K UHD, 16:9)" in labels

    def test_sorted_by_pixel_count(self):
        resolutions = get_vic_resolutions()
        pixels = [r["width"] * r["height"] for r in resolutions]
        assert pixels == sorted(pixels)

    def test_returns_unique(self):
        resolutions = get_vic_resolutions()
        keys = [(r["width"], r["height"]) for r in resolutions]
        assert len(keys) == len(set(keys))


# ---------------------------------------------------------------------------
# FRL_LEVELS
# ---------------------------------------------------------------------------

class TestFrlLevels:

    def test_levels_0_to_6(self):
        levels = [entry["level"] for entry in FRL_LEVELS]
        assert levels == [0, 1, 2, 3, 4, 5, 6]

    def test_count(self):
        assert len(FRL_LEVELS) == 7

    def test_level_0(self):
        assert FRL_LEVELS[0] == {"level": 0, "lanes": 0, "rateGbps": 0, "bandwidthGbps": 0}

    def test_level_6(self):
        assert FRL_LEVELS[6] == {"level": 6, "lanes": 4, "rateGbps": 12, "bandwidthGbps": 48}

    def test_level_3(self):
        assert FRL_LEVELS[3] == {"level": 3, "lanes": 4, "rateGbps": 6, "bandwidthGbps": 24}


# ---------------------------------------------------------------------------
# MAX_SVD_VICS
# ---------------------------------------------------------------------------

class TestMaxSvdVics:

    def test_value(self):
        assert MAX_SVD_VICS == 31


# ---------------------------------------------------------------------------
# REFRESH_RATE_PRESETS
# ---------------------------------------------------------------------------

class TestRefreshRatePresets:

    def test_exact_values(self):
        assert REFRESH_RATE_PRESETS == [24, 30, 48, 60, 75, 90, 120, 144, 165, 240, 360]

    def test_count(self):
        assert len(REFRESH_RATE_PRESETS) == 11


# ---------------------------------------------------------------------------
# COLOR_DEPTH_BITS
# ---------------------------------------------------------------------------

class TestColorDepthBits:

    def test_exact_mapping(self):
        assert COLOR_DEPTH_BITS == {6: 0b001, 8: 0b010, 10: 0b011, 12: 0b100}

    def test_6_bit_value(self):
        assert COLOR_DEPTH_BITS[6] == 0b001

    def test_12_bit_value(self):
        assert COLOR_DEPTH_BITS[12] == 0b100


# ---------------------------------------------------------------------------
# INTERFACE_BITS
# ---------------------------------------------------------------------------

class TestInterfaceBits:

    def test_exact_mapping(self):
        assert INTERFACE_BITS == {"HDMI": 0b0010, "DisplayPort": 0b0101}

    def test_hdmi_value(self):
        assert INTERFACE_BITS["HDMI"] == 0b0010

    def test_dp_value(self):
        assert INTERFACE_BITS["DisplayPort"] == 0b0101


# ---------------------------------------------------------------------------
# AUDIO_CONFIGS
# ---------------------------------------------------------------------------

class TestAudioConfigs:

    def test_stereo(self):
        stereo = AUDIO_CONFIGS["stereo"]
        assert stereo["channels"] == 2
        assert stereo["sadByte1"] == 0x09
        assert stereo["speakerAlloc"] == 0x01
        assert stereo["speakerAlloc2"] == 0x00

    def test_surround51(self):
        s51 = AUDIO_CONFIGS["surround51"]
        assert s51["channels"] == 6
        assert s51["sadByte1"] == 0x0D
        assert s51["speakerAlloc"] == 0x0F
        assert s51["speakerAlloc2"] == 0x00

    def test_surround71(self):
        s71 = AUDIO_CONFIGS["surround71"]
        assert s71["channels"] == 8
        assert s71["sadByte1"] == 0x0F
        assert s71["speakerAlloc"] == 0x0F
        assert s71["speakerAlloc2"] == 0x08


# ---------------------------------------------------------------------------
# Chromaticity bytes
# ---------------------------------------------------------------------------

class TestChromaticity:

    def test_srgb_exact_bytes(self):
        assert SRGB_CHROMATICITY == bytes([
            0x5e, 0xc0, 0xa4, 0x59, 0x4a, 0x98,
            0x25, 0x20, 0x50, 0x54,
        ])

    def test_srgb_length(self):
        assert len(SRGB_CHROMATICITY) == 10

    def test_bt2020_exact_bytes(self):
        assert BT2020_CHROMATICITY == bytes([
            0x78, 0xb1, 0xb5, 0x4a, 0x2b, 0xcc,
            0x21, 0x0b, 0x50, 0x54,
        ])

    def test_bt2020_length(self):
        assert len(BT2020_CHROMATICITY) == 10


# ---------------------------------------------------------------------------
# VIC_TABLE value verification (spot-check entries)
# ---------------------------------------------------------------------------

class TestVicTableValues:

    def test_vic_1(self):
        v = VIC_TABLE[1]
        assert v == {"width": 640, "height": 480, "rate": 60, "clockKhz": 25175}

    def test_vic_16(self):
        v = VIC_TABLE[16]
        assert v == {"width": 1920, "height": 1080, "rate": 60, "clockKhz": 148500}

    def test_vic_97(self):
        v = VIC_TABLE[97]
        assert v == {"width": 3840, "height": 2160, "rate": 60, "clockKhz": 594000}

    def test_vic_199(self):
        v = VIC_TABLE[199]
        assert v == {"width": 7680, "height": 4320, "rate": 60, "clockKhz": 2376000}

    def test_vic_102(self):
        v = VIC_TABLE[102]
        assert v == {"width": 4096, "height": 2160, "rate": 60, "clockKhz": 594000}


# ---------------------------------------------------------------------------
# VIC_STANDARD_TIMINGS value verification (spot-check)
# ---------------------------------------------------------------------------

class TestVicStandardTimingsValues:

    def test_vic_1(self):
        t = VIC_STANDARD_TIMINGS[1]
        assert t["pixelClockKhz"] == 25175
        assert t["hActive"] == 640
        assert t["refreshRate"] == 60

    def test_vic_97(self):
        t = VIC_STANDARD_TIMINGS[97]
        assert t["pixelClockKhz"] == 594000
        assert t["hActive"] == 3840
        assert t["refreshRate"] == 60

    def test_vic_16_hsync_true(self):
        t = VIC_STANDARD_TIMINGS[16]
        assert t["hsyncPol"] is True
        assert t["vsyncPol"] is True


# ---------------------------------------------------------------------------
# ESTABLISHED_TIMINGS_MAP
# ---------------------------------------------------------------------------

class TestEstablishedTimingsMap:

    def test_count(self):
        assert len(ESTABLISHED_TIMINGS_MAP) == 17

    def test_first_entry(self):
        assert ESTABLISHED_TIMINGS_MAP[0] == {
            "width": 720, "height": 400, "rate": 70, "byte": 0, "bit": 7,
        }

    def test_last_entry(self):
        assert ESTABLISHED_TIMINGS_MAP[-1] == {
            "width": 1152, "height": 870, "rate": 75, "byte": 2, "bit": 7,
        }

    def test_vic1_entry(self):
        # 640x480@60 → byte 0, bit 5
        entry = ESTABLISHED_TIMINGS_MAP[2]
        assert entry == {
            "width": 640, "height": 480, "rate": 60, "byte": 0, "bit": 5,
        }


# ---------------------------------------------------------------------------
# get_vic_rates_for_resolution
# ---------------------------------------------------------------------------

class TestGetVicRatesForResolution:

    def test_1080p_rates(self):
        rates = get_vic_rates_for_resolution(1920, 1080)
        assert rates == sorted(rates)
        # 1080p has: 24, 25, 30, 50, 60, 100, 120
        assert rates == [24, 25, 30, 50, 60, 100, 120]

    def test_4k_rates(self):
        rates = get_vic_rates_for_resolution(3840, 2160)
        assert rates == sorted(rates)
        # 4K has: 24, 25, 30, 48, 50, 60, 100, 120
        assert rates == [24, 25, 30, 48, 50, 60, 100, 120]

    def test_no_match(self):
        rates = get_vic_rates_for_resolution(3440, 1440)
        assert rates == []

    def test_8k_rates(self):
        rates = get_vic_rates_for_resolution(7680, 4320)
        assert rates == sorted(rates)
        assert rates == [24, 25, 30, 48, 50, 60, 100, 120]
