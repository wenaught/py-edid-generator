"""Unit tests for dp_bandwidth module — pure functions only.

Port of JS dp-bandwidth.mjs logic:
  - DP_LINK_RATES values match exactly
  - compute_dp_bandwidth formula matches JS
  - find_min_dp_config iterates low→high rates, 1→4 lanes
  - analyze_dp_modes returns results + worstCase
  - parse_edid_decode_output parses canned edid-decode text
  - parse_conformity extracts passes/warnings/fails
  - parse_xml_to_json parses <BLOCKn>hex</BLOCKn> pattern
  - verify_checksums sums 128-byte blocks mod 256
"""

import pytest

from edid_generator.dp_bandwidth import (
    DP_LINK_RATES,
    DP_LANE_COUNTS,
    compute_dp_bandwidth,
    find_min_dp_config,
    analyze_dp_modes,
)


# ============================================================================
# DP_LINK_RATES — verbatim values from JS dp-bandwidth.mjs L3–8
# ============================================================================

class TestDpLinkRates:
    def test_count_and_names(self):
        assert len(DP_LINK_RATES) == 4
        assert [r["name"] for r in DP_LINK_RATES] == ["RBR", "HBR", "HBR2", "HBR3"]

    def test_raw_gbps(self):
        expected = [1.62, 2.7, 5.4, 8.1]
        for i, (got, exp) in enumerate(zip(
            [r["rawGbps"] for r in DP_LINK_RATES], expected
        )):
            assert got == exp, f"RBR/HBR/HBR2/HBR3[{i}] rawGbps"

    def test_effective_gbps(self):
        # raw * 0.8 encoding overhead
        expected = [1.296, 2.16, 4.32, 6.48]
        for i, (got, exp) in enumerate(zip(
            [r["effectiveGbps"] for r in DP_LINK_RATES], expected
        )):
            assert got == exp, f"RBR/HBR/HBR2/HBR3[{i}] effectiveGbps"


# ============================================================================
# DP_LANE_COUNTS
# ============================================================================

class TestDpLaneCounts:
    def test_values(self):
        assert DP_LANE_COUNTS == [1, 2, 4]


# ============================================================================
# compute_dp_bandwidth — JS formula: pixelClockKhz * 1000 * colorDepth * 3 / 1e9
# ============================================================================

class TestComputeDpBandwidth:
    @pytest.mark.parametrize("pixel_clock_khz,color_depth,expected", [
        (148500, 8, 3.564),
        (594000, 8, 14.256),
        (1188000, 10, 35.64),
        (2376000, 12, 85.536),
        (148500, 6, 2.673),
        (25175, 8, 0.6042),
        (25175, 10, 0.75525),
    ])
    def test_formula(self, pixel_clock_khz, color_depth, expected):
        assert compute_dp_bandwidth(pixel_clock_khz, color_depth) == pytest.approx(expected, abs=1e-9)

    def test_returns_float(self):
        result = compute_dp_bandwidth(148500, 8)
        assert isinstance(result, float)


# ============================================================================
# find_min_dp_config — iterates rates low→high, lanes 1→4
# ============================================================================

class TestFindMinDpConfig:
    def test_very_low(self):
        config = find_min_dp_config(0.1)
        assert config is not None
        assert config["lanes"] == 1
        assert config["rate"]["name"] == "RBR"
        assert config["availableGbps"] == 1.296

    def test_1080p8bpc(self):
        bw = compute_dp_bandwidth(148500, 8)  # 3.564 Gbps
        config = find_min_dp_config(bw)
        # RBR 1x = 1.296, RBR 2x = 2.592, RBR 4x = 5.184
        # So it should be RBR 4 lanes (5.184 Gbps) since RBR 2x < 3.564
        assert config is not None
        assert config["rate"]["name"] == "RBR"
        assert config["lanes"] == 4
        assert config["availableGbps"] == 5.184

    def test_4k60_8bpc(self):
        bw = compute_dp_bandwidth(594000, 8)  # 14.256 Gbps
        config = find_min_dp_config(bw)
        # HBR2 4x = 4.32*4 = 17.28 Gbps
        assert config is not None
        assert config["rate"]["name"] == "HBR2"
        assert config["lanes"] == 4
        assert config["availableGbps"] == 17.28

    def test_4k120_10bpc(self):
        bw = compute_dp_bandwidth(1188000, 10)  # 35.64 Gbps
        config = find_min_dp_config(bw)
        # HBR3 4x = 6.48*4 = 25.92 — not enough → None
        assert config is None

    def test_hbr_match(self):
        # 2.5 Gbps — RBR 1x = 1.296 too low, RBR 2x = 2.592 matches
        config = find_min_dp_config(2.5)
        assert config is not None
        assert config["rate"]["name"] == "RBR"
        assert config["lanes"] == 2
        assert config["availableGbps"] == 2.592

    def test_exact_boundary(self):
        # Exactly 1.296 → RBR 1x matches exactly
        config = find_min_dp_config(1.296)
        assert config is not None
        assert config["rate"]["name"] == "RBR"
        assert config["lanes"] == 1
        assert config["availableGbps"] == 1.296

    def test_just_over_rbr1(self):
        # 1.297 → RBR 1x = 1.296 too low, RBR 2x = 2.592
        config = find_min_dp_config(1.297)
        assert config is not None
        assert config["rate"]["name"] == "RBR"
        assert config["lanes"] == 2

    def test_iterates_low_to_high(self):
        # A value that fits RBR 4x should NOT pick HBR 1x
        config = find_min_dp_config(4.0)
        assert config["rate"]["name"] == "RBR"

    def test_none_when_exceeds_all(self):
        assert find_min_dp_config(100.0) is None


# ============================================================================
# analyze_dp_modes
# ============================================================================

class TestAnalyzeDpModes:
    def test_basic_analysis(self):
        modes = [
            {"width": 1920, "height": 1080, "rate": 60, "pixelClockKhz": 148500},
            {"width": 3840, "height": 2160, "rate": 60, "pixelClockKhz": 594000},
        ]
        result = analyze_dp_modes(modes, 8)

        assert len(result["results"]) == 2
        r0 = result["results"][0]
        assert r0["width"] == 1920
        assert r0["height"] == 1080
        assert r0["rate"] == 60
        assert r0["pixelClockMhz"] == 148.5
        assert r0["requiredGbps"] == pytest.approx(3.564, abs=1e-9)
        assert r0["config"] is not None

        wc = result["worstCase"]
        assert wc is not None
        assert wc["width"] == 3840
        assert wc["height"] == 2160
        assert wc["requiredGbps"] == pytest.approx(14.256, abs=1e-9)

    def test_single_mode(self):
        modes = [
            {"width": 2560, "height": 1440, "rate": 60, "pixelClockKhz": 241500},
        ]
        result = analyze_dp_modes(modes, 8)
        assert len(result["results"]) == 1
        assert result["worstCase"] is result["results"][0]

    def test_empty_modes(self):
        result = analyze_dp_modes([], 8)
        assert result["results"] == []
        assert result["worstCase"] is None

    def test_worst_case_tie(self):
        modes = [
            {"width": 1920, "height": 1080, "rate": 60, "pixelClockKhz": 148500},
            {"width": 2560, "height": 1440, "rate": 60, "pixelClockKhz": 241500},
        ]
        result = analyze_dp_modes(modes, 8)
        assert result["worstCase"]["pixelClockMhz"] == 241.5


# ============================================================================
# Canned text that MATCHES real edid-decode 1.32.0 output format
# ============================================================================

CANNED_TEXT = (
    "Block 0, Base EDID:\n"
    "  EDID Structure Version & Revision: 1.3\n"
    "  Vendor & Product Identification:\n"
    "    Manufacturer: TST\n"
    "    Model: 0\n"
    "    Made in: week 52 of 2026\n"
    "  Basic Display Parameters & Features:\n"
    "    Digital display\n"
    "    Maximum image size:\n"
    "      52 cm x 29 cm\n"
    "    Gamma: 2.20\n"
    "    DPMS levels: Standby Suspend Off\n"
    "    RGB color display\n"
    "    First detailed timing is the preferred timing\n"
    "  Color Characteristics:\n"
    "    Red  : 0.6416, 0.3486\n"
    "    Green: 0.2919, 0.5957\n"
    "    Blue : 0.1474, 0.1250\n"
    "    White: 0.3125, 0.3281\n"
    "  Established Timings I & II: none\n"
    "  Standard Timings:\n"
    "    DMT 0x52:  1920x1080   60.000000 Hz  16:9     67.500 kHz    148.500000 MHz\n"
    "  Detailed Timing Descriptors:\n"
    "    DTD 1:  1920x1080   60.000000 Hz  16:9     67.500 kHz    148.500000 MHz (508 mm x 286 mm)\n"
    "                 Hfront   88 Hsync  44 Hback  148 Hpol P\n"
    "                 Vfront    4 Vsync   5 Vback   36 Vpol P\n"
    "    Display Range Limits:\n"
    "      Monitor ranges (GTF): 59-61 Hz V, 30-68 kHz H, max dotclock 160 MHz\n"
    "    Display Product Name: 'TestDisplay'\n"
    "    Display Product Serial Number: 'SN12345'\n"
    "  Extension blocks: 1\n"
    "Checksum: 0xd7\n"
    "\n"
    "----------------\n"
    "\n"
    "Block 1, CTA-861 Extension Block:\n"
    "  Revision: 3\n"
    "  Underscans IT Video Formats by default\n"
    "  Basic audio support\n"
    "  Native detailed modes: 1\n"
    "  Video Data Block:\n"
    "    VIC  16:  1920x1080   60.000000 Hz  16:9     67.500 kHz    148.500000 MHz\n"
    "    VIC   1:   640x480    59.940476 Hz   4:3     31.469 kHz     25.175000 MHz\n"
    "  Vendor-Specific Data Block (HDMI), OUI 00-0C-03:\n"
    "    Source physical address: 1.0.0.0\n"
    "    Maximum TMDS clock: 594 MHz\n"
    "    DC_30bit\n"
    "    DC_36bit\n"
    "    DC_Y444\n"
    "  Vendor-Specific Data Block (HDMI Forum), OUI C4-5D-D8:\n"
    "    Version: 1\n"
    "    Maximum TMDS Character Rate: 594 MHz\n"
    "    Max Fixed Rate Link: HBR3\n"
    "    Supports VESA DSC\n"
    "  Audio Data Block:\n"
    "    Linear PCM:\n"
    "      Max channels: 2\n"
    "      Supported sample rates (kHz): 32 44.1 48 88.2 96 176.4 192\n"
    "      Supported sample sizes (bits): 16 20 24\n"
    "  Speaker Allocation Data Block:\n"
    "    FL/FR - Front Left/Right\n"
    "  Colorimetry Data Block:\n"
    "    BT709\n"
    "    sRGB\n"
    "    BT2020\n"
    "  HDR Static Metadata Data Block:\n"
    "    Electro optical transfer functions:\n"
    "      Traditional gamma\n"
    "      SMPTE ST2084\n"
    "    Supported static metadata descriptors:\n"
    "      Static metadata type 1\n"
    "Checksum: 0xce  Unused space in Extension Block: 97 bytes\n"
    "\n"
    "----------------\n"
    "\n"
    "edid-decode 1.32.0\n"
    "\n"
    "EDID conformity: PASS\n"
    "\n"
    "  Warnings:\n"
    "    The first DTD are not identical\n"
    "    Some other warning\n"
    "    Block 0: something\n"
    "\n"
    "  Failures:\n"
    "    Some failure\n"
)


def _parse(text):
    from tests.e2e_helpers import parse_edid_decode_output
    return parse_edid_decode_output(text)


class TestParseEdidDecodeOutput:
    def test_version(self):
        result = _parse(CANNED_TEXT)
        assert result["version"] == "1.3"

    def test_manufacturer(self):
        result = _parse(CANNED_TEXT)
        assert result["manufacturer"] == "TST"

    def test_display_name(self):
        result = _parse(CANNED_TEXT)
        assert result["displayName"] == "TestDisplay"

    def test_serial_number(self):
        result = _parse(CANNED_TEXT)
        assert result["serialNumber"] == "SN12345"

    def test_image_size(self):
        result = _parse(CANNED_TEXT)
        assert result["imageSize"] == {"h": 52, "v": 29}

    def test_gamma(self):
        result = _parse(CANNED_TEXT)
        assert result["gamma"] == 2.2

    def test_color_depth(self):
        text = CANNED_TEXT.replace(
            "EDID conformity: PASS",
            "Bits per primary color channel: 10\nEDID conformity: PASS"
        )
        result = _parse(text)
        assert result["colorDepth"] == 10

    def test_display_interface(self):
        text = CANNED_TEXT.replace(
            "EDID conformity: PASS",
            "DisplayPort interface\nEDID conformity: PASS"
        )
        result = _parse(text)
        assert result["interface"] == "DisplayPort"

    def test_hdmi_interface(self):
        text = CANNED_TEXT.replace(
            "EDID conformity: PASS",
            "HDMI-a interface\nEDID conformity: PASS"
        )
        result = _parse(text)
        assert result["interface"] == "HDMI-a"

    def test_dtds(self):
        result = _parse(CANNED_TEXT)
        assert len(result["dtds"]) >= 1
        dtd = result["dtds"][0]
        assert dtd["width"] == 1920
        assert dtd["height"] == 1080
        assert abs(dtd["refresh"] - 60.0) < 0.1
        assert abs(dtd["pixelClockMhz"] - 148.5) < 0.1
        assert dtd["hpol"] in ("HIGH", "LOW", "H", "P")
        assert dtd["vpol"] in ("HIGH", "LOW", "H", "P")

    def test_vics(self):
        result = _parse(CANNED_TEXT)
        assert result["vics"] == [16, 1]

    def test_hdmi_vsdb(self):
        result = _parse(CANNED_TEXT)
        assert result["hdmi"] is not None
        assert result["hdmi"]["maxTmds"] == 594
        assert result["hdmi"]["dc30bit"] is True
        assert result["hdmi"]["dc36bit"] is True
        assert result["hdmi"]["dcY444"] is True

    def test_hdmi_forum_vsdb(self):
        result = _parse(CANNED_TEXT)
        assert result["hdmiForum"] is not None
        assert result["hdmiForum"]["maxTmds"] == 594
        assert result["hdmiForum"]["frl"] == "HBR3"
        assert result["hdmiForum"]["dsc"] is True

    def test_audio(self):
        result = _parse(CANNED_TEXT)
        assert result["audio"] is not None
        assert result["audio"]["format"] == "Linear PCM"
        assert result["audio"]["maxChannels"] == 2
        assert result["audio"]["sampleRates"] == [32, 44.1, 48, 88.2, 96, 176.4, 192]
        assert result["audio"]["sampleSizes"] == [16, 20, 24]

    def test_speakers(self):
        result = _parse(CANNED_TEXT)
        assert "FL/FR" in result["speakers"]

    def test_hdr(self):
        result = _parse(CANNED_TEXT)
        assert result["hdr"] is not None
        assert "Traditional gamma" in result["hdr"]["eotfs"]
        assert "SMPTE ST2084" in result["hdr"]["eotfs"]

    def test_colorimetry(self):
        result = _parse(CANNED_TEXT)
        assert "BT709" in result["colorimetry"]
        assert "sRGB" in result["colorimetry"]
        assert "BT2020" in result["colorimetry"]

    def test_conformity(self):
        result = _parse(CANNED_TEXT)
        assert result["conformity"] == "PASS"

    def test_defaults_null(self):
        from tests.e2e_helpers import parse_edid_decode_output
        result = parse_edid_decode_output("EDID Structure Version Revision: 1.3\n")
        assert result["version"] is None
        assert result["manufacturer"] is None
        assert result["displayName"] is None
        assert result["serialNumber"] is None
        assert result["imageSize"] is None
        assert result["gamma"] is None
        assert result["colorDepth"] is None
        assert result["interface"] is None
        assert result["dtds"] == []
        assert result["vics"] == []
        assert result["hdmi"] is None
        assert result["hdmiForum"] is None
        assert result["audio"] is None
        assert result["speakers"] == []
        assert result["hdr"] is None
        assert result["colorimetry"] == []
        assert result["conformity"] is None


# ============================================================================
# parse_conformity — canned text tests
# ============================================================================

def _parse_conformity(text):
    from tests.e2e_helpers import parse_conformity
    return parse_conformity(text)


class TestParseConformity:
    def test_pass(self):
        text = (
            "EDID conformity: PASS\n"
            "\n"
            "  Warnings:\n"
            "    The first DTD are not identical\n"
            "    Some other warning\n"
            "    Block 0: something\n"
            "\n"
            "  Failures:\n"
            "    Some failure\n"
        )
        result = _parse_conformity(text)
        assert result["passes"] is True
        assert len(result["warnings"]) == 2
        assert "The first DTD are not identical" in result["warnings"]
        assert "Some other warning" in result["warnings"]
        assert len(result["fails"]) == 1
        assert "Some failure" in result["fails"]

    def test_fail(self):
        text = (
            "EDID conformity: FAIL\n"
            "\n"
            "  Warnings:\n"
            "  Failures:\n"
            "    Some failure\n"
        )
        result = _parse_conformity(text)
        assert result["passes"] is False

    def test_no_warnings(self):
        text = "EDID conformity: PASS\n"
        result = _parse_conformity(text)
        assert result["warnings"] == []

    def test_no_fails(self):
        text = (
            "EDID conformity: PASS\n"
            "\n"
            "  Warnings:\n"
            "    A warning\n"
        )
        result = _parse_conformity(text)
        assert result["fails"] == []


# ============================================================================
# parse_xml_to_json
# ============================================================================

def _parse_xml(xml):
    from tests.e2e_helpers import parse_xml_to_json
    return parse_xml_to_json(xml)


class TestParseXmlToJson:
    def test_basic_blocks(self):
        result = _parse_xml(
            "<BLOCK0>00FFFFFFFFFFFF0054E2000000000000</BLOCK0>"
            "<BLOCK1>000000FFFFFFFFFFFF0054E2000000000000</BLOCK1>"
        )
        assert len(result["blocks"]) == 2
        assert result["blocks"][0]["index"] == 0
        assert result["blocks"][0]["hex"] == "00FFFFFFFFFFFF0054E2000000000000"
        assert result["blocks"][1]["index"] == 1
        assert result["blocks"][1]["hex"] == "000000FFFFFFFFFFFF0054E2000000000000"

    def test_single_block(self):
        result = _parse_xml("<BLOCK0>AABBCCDD</BLOCK0>")
        assert len(result["blocks"]) == 1
        assert result["blocks"][0]["index"] == 0
        assert result["blocks"][0]["hex"] == "AABBCCDD"

    def test_empty_xml(self):
        result = _parse_xml("")
        assert result["blocks"] == []

    def test_hex_validation(self):
        result = _parse_xml("<BLOCK0>0123456789ABCDEF0123456789ABCDEF</BLOCK0>")
        assert len(result["blocks"][0]["hex"]) == 32


# ============================================================================
# verify_checksums
# ============================================================================

def _verify(data):
    from tests.e2e_helpers import verify_checksums
    return verify_checksums(data)


class TestVerifyChecksums:
    def test_valid_checksum_block(self):
        result = _verify(bytes(128))
        assert len(result) == 1
        assert result[0]["valid"] is True
        assert result[0]["block"] == 0

    def test_valid_multi_block(self):
        result = _verify(bytes(128) + bytes(128))
        assert len(result) == 2
        assert all(r["valid"] for r in result)

    def test_invalid_checksum(self):
        result = _verify(bytes([1]) + bytes(127))
        assert len(result) == 1
        assert result[0]["valid"] is False

    def test_valid_with_checksum_byte(self):
        data = bytearray(128)
        for i in range(127):
            data[i] = 0x55
        s = sum(data[:127]) % 256
        data[127] = (256 - s) % 256
        result = _verify(bytes(data))
        assert result[0]["valid"] is True

    def test_block_count(self):
        result = _verify(bytes(256))
        assert len(result) == 2
        assert result[0]["block"] == 0
        assert result[1]["block"] == 1
