"""E2E suite: generate EDIDs with the Python port and validate with edid-decode.

Port of the JS suite at ../edid-generator/tests/edid.test.mjs (read-only).
Skips entirely when ``edid-decode`` is not on PATH.
"""

import re
import shutil

import pytest

from edid_generator.classification import classify_modes
from tests.e2e_helpers import (
    filter_inherent_warnings,
    generate_and_decode,
    generate_edid,
    verify_checksums,
)

pytestmark = pytest.mark.skipif(
    shutil.which("edid-decode") is None, reason="edid-decode not on PATH"
)


# ============================================================================
# Test Group 1: Basic EDID Generation & Conformity
# ============================================================================
def test_group1_1080p_hdmi_basic():
    result = generate_and_decode({
        "displayName": "TestDisplay",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["manufacturer"] == "TST"
    assert result["parsed"]["displayName"] == "TestDisplay"
    assert result["parsed"]["version"] == "1.3"
    assert len(result["parsed"]["dtds"]) >= 1
    assert result["parsed"]["dtds"][0]["width"] == 1920
    assert result["parsed"]["dtds"][0]["height"] == 1080
    assert 1 in result["parsed"]["vics"]
    assert 16 in result["parsed"]["vics"]


def test_group1_1080p_dp_basic():
    result = generate_and_decode({
        "displayName": "DPDisplay",
        "mfgId": "TST",
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["version"] == "1.4"
    assert result["parsed"]["interface"] == "DisplayPort"
    assert result["parsed"]["colorDepth"] == 8


def test_group1_720p_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "modes": [{"width": 1280, "height": 720, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert 4 in result["parsed"]["vics"]
    assert 1 in result["parsed"]["vics"]


def test_group1_640x480_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "modes": [{"width": 640, "height": 480, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []
    assert 1 in result["parsed"]["vics"]


# ============================================================================
# Test Group 2: Multi-Resolution
# ============================================================================
def test_group2_4k_1080p_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60]},
            {"width": 1920, "height": 1080, "rates": [60]},
        ],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert 97 in result["parsed"]["vics"]
    assert 16 in result["parsed"]["vics"]
    assert len(result["parsed"]["dtds"]) >= 1


def test_group2_1440p_1080p_dp():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [
            {"width": 2560, "height": 1440, "rates": [60]},
            {"width": 1920, "height": 1080, "rates": [60]},
        ],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []
    has_1440p = any(d["width"] == 2560 and d["height"] == 1440 for d in result["parsed"]["dtds"])
    assert has_1440p
    assert 16 in result["parsed"]["vics"]


def test_group2_three_resolutions():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60]},
            {"width": 2560, "height": 1440, "rates": [60]},
            {"width": 1920, "height": 1080, "rates": [60]},
        ],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert 97 in result["parsed"]["vics"]
    assert 16 in result["parsed"]["vics"]
    assert 1 in result["parsed"]["vics"]
    has_1440p = any(d["width"] == 2560 and d["height"] == 1440 for d in result["parsed"]["dtds"])
    assert has_1440p


# ============================================================================
# Test Group 3: Color Depth & HDR
# ============================================================================
def test_group3_10bpc_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 10,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["hdmi"] is not None
    assert result["parsed"]["hdmi"]["dc30bit"] is True


def test_group3_12bpc_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 12,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["hdmi"] is not None
    assert result["parsed"]["hdmi"]["dc36bit"] is True
    assert result["parsed"]["hdmi"]["dc30bit"] is True


def test_group3_10bpc_dp():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 10,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["colorDepth"] == 10


def test_group3_hdr10_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 10,
        "hdr": True,
        "modes": [{"width": 3840, "height": 2160, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["hdr"] is not None
    eotfs = result["parsed"]["hdr"]["eotfs"]
    assert any("Traditional gamma" in e for e in eotfs)
    assert any("SMPTE ST2084" in e for e in eotfs)
    assert any("BT2020" in c for c in result["parsed"]["colorimetry"])
    assert result["parsed"]["hdmi"]["dc30bit"] is True


def test_group3_6bpc_dp():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 6,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["colorDepth"] == 6


# ============================================================================
# Test Group 4: Audio (HDMI only)
# ============================================================================
def test_group4_stereo():
    result = generate_and_decode({
        "iface": "HDMI",
        "audio": "stereo",
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["audio"] is not None
    assert result["parsed"]["audio"]["format"] == "Linear PCM"
    assert result["parsed"]["audio"]["maxChannels"] == 2
    assert "FL/FR" in result["parsed"]["speakers"]


def test_group4_surround51():
    result = generate_and_decode({
        "iface": "HDMI",
        "audio": "surround51",
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["audio"] is not None
    assert result["parsed"]["audio"]["maxChannels"] == 6
    assert "FL/FR" in result["parsed"]["speakers"]
    assert "LFE1" in result["parsed"]["speakers"]
    assert "FC" in result["parsed"]["speakers"]
    assert "BL/BR" in result["parsed"]["speakers"]


def test_group4_surround71():
    result = generate_and_decode({
        "iface": "HDMI",
        "audio": "surround71",
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["audio"] is not None
    assert result["parsed"]["audio"]["maxChannels"] == 8
    assert "LS/RS" in result["parsed"]["speakers"]


def test_group4_no_audio():
    result = generate_and_decode({
        "iface": "HDMI",
        "audio": None,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["audio"] is None


# ============================================================================
# Test Group 5: High Refresh Rates
# ============================================================================
def test_group5_1080p144_hz_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [{"width": 1920, "height": 1080, "rates": [144]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []
    has_144 = any(
        d["width"] == 1920 and d["height"] == 1080 and abs(d["refresh"] - 144) < 1
        for d in result["parsed"]["dtds"]
    )
    assert has_144


def test_group5_1440p240_hz_dp():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [{"width": 2560, "height": 1440, "rates": [240]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    # 240Hz exceeds DTD pixel clock limit → DisplayID Type VII
    assert re.search(r"2560x1440\s+239\.\d+\s*Hz", result["decode"]["text"])


# ============================================================================
# Test Group 6: Custom/Non-standard Resolutions
# ============================================================================
def test_group6_2560x1080_ultrawide():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [{"width": 2560, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    has_uw = any(d["width"] == 2560 and d["height"] == 1080 for d in result["parsed"]["dtds"])
    assert has_uw


def test_group6_3440x1440_ultrawide():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [{"width": 3440, "height": 1440, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    has_uw = any(d["width"] == 3440 and d["height"] == 1440 for d in result["parsed"]["dtds"])
    assert has_uw


# ============================================================================
# Test Group 7: Display Name & Manufacturer
# ============================================================================
def test_group7_max_length_name():
    result = generate_and_decode({
        "displayName": "ABCDEFGHIJKLM",
        "iface": "HDMI",
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["displayName"] == "ABCDEFGHIJKLM"


def test_group7_mfgid_abc():
    result = generate_and_decode({
        "mfgId": "ABC",
        "iface": "HDMI",
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["manufacturer"] == "ABC"


def test_group7_mfgid_xyz():
    result = generate_and_decode({
        "mfgId": "XYZ",
        "iface": "HDMI",
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["parsed"]["manufacturer"] == "XYZ"


# ============================================================================
# Test Group 8: XML Output Verification
# ============================================================================
def test_group8_block_count():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    expected_blocks = len(result["binary"]) // 128
    assert result["decode"]["xmlJson"] is not None
    assert len(result["decode"]["xmlJson"]["blocks"]) == expected_blocks


def test_group8_hex_integrity():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [{"width": 1920, "height": 1080, "rates": [60]}],
    })
    assert result["decode"]["xmlJson"] is not None
    for block in result["decode"]["xmlJson"]["blocks"]:
        assert len(block["hex"]) == 256
        assert re.match(r"^[0-9A-Fa-f]+$", block["hex"])


def test_group8_checksums_complex():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 10,
        "hdr": True,
        "audio": "surround71",
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60]},
            {"width": 1920, "height": 1080, "rates": [60]},
        ],
    })
    checksums = verify_checksums(result["binary"])
    for cs in checksums:
        assert cs["valid"] is True


def test_group8_dp_single_block():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [{"width": 2560, "height": 1440, "rates": [60]}],
    })
    expected_blocks = len(result["binary"]) // 128
    assert result["decode"]["xmlJson"] is not None
    assert len(result["decode"]["xmlJson"]["blocks"]) == expected_blocks


# ============================================================================
# Test Group 9: Edge Cases
# ============================================================================
def test_group9_dp_single_non_vic():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [{"width": 2560, "height": 1440, "rates": [60]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert len(result["binary"]) == 128


def test_group9_frl_4k120():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 10,
        "modes": [{"width": 3840, "height": 2160, "rates": [120]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert result["classification"].needs_frl is True
    assert result["parsed"]["hdmiForum"] is not None
    assert result["parsed"]["hdmiForum"]["frl"] is not None


def test_group9_multiple_rates_same_resolution():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [{"width": 1920, "height": 1080, "rates": [60, 24]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert len(result["decode"]["warnings"]) == 0
    assert 16 in result["parsed"]["vics"]
    assert 32 in result["parsed"]["vics"]


def test_group9_dp_vic_gets_cta():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [
            {"width": 2560, "height": 1440, "rates": [60]},
            {"width": 1920, "height": 1080, "rates": [60]},
        ],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []
    assert 16 in result["parsed"]["vics"]
    assert len(result["binary"]) > 128


# ============================================================================
# Test Group 10: Full HDMI HDR 10bit Multi-Resolution Multi-Rate + Custom
# ============================================================================
@pytest.fixture
def kitchen_sink():
    return generate_and_decode({
        "displayName": "KitchenSink",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 10,
        "hdr": True,
        "audio": "stereo",
        "modes": [
            {"width": 1280, "height": 720,  "rates": [60, 120, 144, 240]},
            {"width": 1920, "height": 1080, "rates": [60, 120, 144, 240]},
            {"width": 2560, "height": 1440, "rates": [60, 120, 144, 240]},
            {"width": 3456, "height": 2234, "rates": [240]},
            {"width": 3840, "height": 2160, "rates": [60, 120, 144, 240]},
        ],
    })


def test_group10_conformity(kitchen_sink):
    result = kitchen_sink
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group10_no_inherent_warnings(kitchen_sink):
    result = kitchen_sink
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group10_edid_version(kitchen_sink):
    result = kitchen_sink
    assert result["parsed"]["version"] == "1.3"


def test_group10_manufacturer_and_name(kitchen_sink):
    result = kitchen_sink
    assert result["parsed"]["manufacturer"] == "TST"
    assert result["parsed"]["displayName"] == "KitchenSink"


def test_group10_vics(kitchen_sink):
    result = kitchen_sink
    assert 1 in result["parsed"]["vics"]
    assert 4 in result["parsed"]["vics"]
    assert 16 in result["parsed"]["vics"]
    assert 63 in result["parsed"]["vics"]
    assert 97 in result["parsed"]["vics"]


def test_group10_dtds_within_clock_limit(kitchen_sink):
    result = kitchen_sink
    dtds = result["parsed"]["dtds"]
    assert any(d["width"] == 1280 and d["height"] == 720 and abs(d["refresh"] - 120) < 1 for d in dtds)
    assert any(d["width"] == 1280 and d["height"] == 720 and abs(d["refresh"] - 144) < 1 for d in dtds)
    assert any(d["width"] == 1280 and d["height"] == 720 and abs(d["refresh"] - 240) < 1 for d in dtds)
    assert any(d["width"] == 1920 and d["height"] == 1080 and abs(d["refresh"] - 144) < 1 for d in dtds)
    assert any(d["width"] == 1920 and d["height"] == 1080 and abs(d["refresh"] - 240) < 1 for d in dtds)
    assert any(d["width"] == 2560 and d["height"] == 1440 and abs(d["refresh"] - 60) < 1 for d in dtds)
    assert any(d["width"] == 2560 and d["height"] == 1440 and abs(d["refresh"] - 120) < 1 for d in dtds)
    assert any(d["width"] == 2560 and d["height"] == 1440 and abs(d["refresh"] - 144) < 1 for d in dtds)


def test_group10_displayid_blocks(kitchen_sink):
    result = kitchen_sink
    text = result["decode"]["text"]
    assert re.search(r"2560x1440\s+239\.\d+\s*Hz", text)
    assert re.search(r"3456x2234\s+239\.\d+\s*Hz", text)
    assert re.search(r"3840x2160\s+143\.\d+\s*Hz", text)


def test_group10_hdr_colorimetry(kitchen_sink):
    result = kitchen_sink
    assert result["parsed"]["hdr"] is not None
    eotfs = result["parsed"]["hdr"]["eotfs"]
    assert any("Traditional gamma" in e for e in eotfs)
    assert any("SMPTE ST2084" in e for e in eotfs)
    assert any("BT2020" in c for c in result["parsed"]["colorimetry"])


def test_group10_10bpc_deep_color(kitchen_sink):
    result = kitchen_sink
    assert result["parsed"]["hdmi"] is not None
    assert result["parsed"]["hdmi"]["dc30bit"] is True
    assert result["parsed"]["hdmi"]["dcY444"] is True


def test_group10_hdmi_forum_frl(kitchen_sink):
    result = kitchen_sink
    assert result["parsed"]["hdmiForum"] is not None
    assert result["classification"].needs_frl is True
    assert result["parsed"]["hdmiForum"]["frl"] is not None
    assert result["parsed"]["hdmiForum"]["dsc"] is True


def test_group10_stereo_audio(kitchen_sink):
    result = kitchen_sink
    assert result["parsed"]["audio"] is not None
    assert result["parsed"]["audio"]["format"] == "Linear PCM"
    assert result["parsed"]["audio"]["maxChannels"] == 2
    assert 48 in result["parsed"]["audio"]["sampleRates"]
    assert 44.1 in result["parsed"]["audio"]["sampleRates"]
    assert 32 in result["parsed"]["audio"]["sampleRates"]
    assert 24 in result["parsed"]["audio"]["sampleSizes"]
    assert 20 in result["parsed"]["audio"]["sampleSizes"]
    assert 16 in result["parsed"]["audio"]["sampleSizes"]
    assert "FL/FR" in result["parsed"]["speakers"]


def test_group10_multi_block_structure(kitchen_sink):
    result = kitchen_sink
    block_count = len(result["binary"]) // 128
    assert block_count == 6
    checksums = verify_checksums(result["binary"])
    for cs in checksums:
        assert cs["valid"] is True


def test_group10_xml_block_count(kitchen_sink):
    result = kitchen_sink
    assert result["decode"]["xmlJson"] is not None
    assert len(result["decode"]["xmlJson"]["blocks"]) == len(result["binary"]) // 128
    for block in result["decode"]["xmlJson"]["blocks"]:
        assert len(block["hex"]) == 256
        assert re.match(r"^[0-9A-Fa-f]+$", block["hex"])


# ============================================================================
# Test Group 11: Extreme – Many VIC Resolutions (max SVD capacity)
# ============================================================================
@pytest.fixture
def many_vics():
    return generate_and_decode({
        "displayName": "ManyVICs",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 10,
        "hdr": True,
        "audio": "surround71",
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60, 24, 25, 30, 50]},
            {"width": 1920, "height": 1080, "rates": [60, 50, 24, 25, 30, 120, 100]},
            {"width": 1280, "height": 720, "rates": [60, 50]},
            {"width": 720, "height": 480, "rates": [60]},
            {"width": 720, "height": 576, "rates": [50]},
        ],
    })


def test_group11_conformity(many_vics):
    result = many_vics
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group11_no_inherent_warnings(many_vics):
    result = many_vics
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group11_all_expected_vics(many_vics):
    result = many_vics
    vics = result["parsed"]["vics"]
    assert 1 in vics
    assert 4 in vics
    assert 19 in vics
    assert 2 in vics
    assert 17 in vics
    assert 16 in vics
    assert 31 in vics
    assert 32 in vics
    assert 33 in vics
    assert 34 in vics
    assert 63 in vics
    assert 64 in vics
    assert 93 in vics
    assert 94 in vics
    assert 95 in vics
    assert 96 in vics
    assert 97 in vics


def test_group11_vic_count(many_vics):
    assert len(many_vics["parsed"]["vics"]) >= 17


def test_group11_multi_block(many_vics):
    result = many_vics
    block_count = len(result["binary"]) // 128
    assert block_count >= 2
    checksums = verify_checksums(result["binary"])
    for cs in checksums:
        assert cs["valid"] is True


def test_group11_frl_required(many_vics):
    result = many_vics
    assert result["classification"].needs_frl is True
    assert result["classification"].frl_level >= 2


def test_group11_hdr_deep_color_audio(many_vics):
    result = many_vics
    assert result["parsed"]["hdr"] is not None
    assert result["parsed"]["hdmi"]["dc30bit"] is True
    assert result["parsed"]["audio"]["maxChannels"] == 8
    assert "LS/RS" in result["parsed"]["speakers"]


# ============================================================================
# Test Group 12: Extreme – Many Custom Resolutions
# ============================================================================
@pytest.fixture
def many_custom():
    return generate_and_decode({
        "displayName": "CustomModes",
        "mfgId": "TST",
        "iface": "DisplayPort",
        "colorDepth": 10,
        "modes": [
            {"width": 2560, "height": 1080, "rates": [60]},
            {"width": 3440, "height": 1440, "rates": [60]},
            {"width": 3840, "height": 1600, "rates": [60]},
            {"width": 1920, "height": 1200, "rates": [60]},
            {"width": 2560, "height": 1600, "rates": [60]},
            {"width": 1280, "height": 1024, "rates": [60]},
            {"width": 1680, "height": 1050, "rates": [60]},
            {"width": 1366, "height": 768, "rates": [60]},
            {"width": 1600, "height": 900, "rates": [60]},
            {"width": 1440, "height": 900, "rates": [60]},
            {"width": 2048, "height": 1152, "rates": [60]},
            {"width": 3000, "height": 2000, "rates": [60]},
            {"width": 2880, "height": 1620, "rates": [60]},
        ],
    })


def test_group12_conformity(many_custom):
    result = many_custom
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group12_no_inherent_warnings(many_custom):
    result = many_custom
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group12_custom_resolutions_as_dtds(many_custom):
    result = many_custom
    dtds = result["parsed"]["dtds"]
    custom_resolutions = [
        (2560, 1080), (3840, 1600),
        (1920, 1200), (2560, 1600), (1280, 1024),
        (1680, 1050), (1366, 768), (1600, 900),
        (1440, 900), (2048, 1152), (3000, 2000),
        (2880, 1620),
    ]
    for w, h in custom_resolutions:
        found = any(d["width"] == w and d["height"] == h for d in dtds)
        assert found


def test_group12_many_dtds_multiple_cea_blocks(many_custom):
    assert len(many_custom["parsed"]["dtds"]) >= 12


def test_group12_valid_checksums(many_custom):
    checksums = verify_checksums(many_custom["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# ============================================================================
# Test Group 13: Extreme – Single Resolution with All Preset Refresh Rates
# ============================================================================
@pytest.fixture
def all_rates():
    return generate_and_decode({
        "displayName": "AllRates",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [
            {"width": 1920, "height": 1080, "rates": [24, 30, 48, 60, 75, 90, 120, 144, 165, 240, 360]},
        ],
    })


def test_group13_conformity(all_rates):
    result = all_rates
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group13_no_inherent_warnings(all_rates):
    result = all_rates
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group13_vics_for_standard_rates(all_rates):
    result = all_rates
    assert 32 in result["parsed"]["vics"]
    assert 34 in result["parsed"]["vics"]
    assert 16 in result["parsed"]["vics"]
    assert 63 in result["parsed"]["vics"]


def test_group13_dtds_for_non_vic_rates(all_rates):
    result = all_rates
    dtds = result["parsed"]["dtds"]
    for rate in [48, 75, 90, 144, 165, 240]:
        found = any(
            d["width"] == 1920 and d["height"] == 1080 and abs(d["refresh"] - rate) < 1.5
            for d in dtds
        )
        assert found


def test_group13_360hz_displayid(all_rates):
    result = all_rates
    assert len(result["classification"].display_id_modes) >= 1
    assert re.search(r"1920x1080\s+359\.\d+\s*Hz", result["decode"]["text"])


def test_group13_valid_checksums(all_rates):
    checksums = verify_checksums(all_rates["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# ============================================================================
# Test Group 14: Extreme – 8K Fully Loaded HDMI
# ============================================================================
@pytest.fixture
def eight_k_monster():
    return generate_and_decode({
        "displayName": "8KMonster",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 12,
        "hdr": True,
        "audio": "surround71",
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60, 120, 144]},
            {"width": 7680, "height": 4320, "rates": [60, 120]},
            {"width": 1920, "height": 1080, "rates": [60]},
        ],
    })


def test_group14_conformity(eight_k_monster):
    result = eight_k_monster
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group14_no_inherent_warnings(eight_k_monster):
    result = eight_k_monster
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group14_12bpc_deep_color(eight_k_monster):
    result = eight_k_monster
    assert result["parsed"]["hdmi"]["dc36bit"] is True
    assert result["parsed"]["hdmi"]["dc30bit"] is True


def test_group14_frl_level_6(eight_k_monster):
    result = eight_k_monster
    assert result["classification"].needs_frl is True
    assert result["classification"].frl_level == 6


def test_group14_8k_vics(eight_k_monster):
    result = eight_k_monster
    assert 199 in result["parsed"]["vics"]
    assert 201 in result["parsed"]["vics"]


def test_group14_displayid_4k144(eight_k_monster):
    result = eight_k_monster
    assert result["classification"].needs_display_id is True
    assert re.search(r"3840x2160\s+143\.\d+\s*Hz", result["decode"]["text"])


def test_group14_71_audio_speakers(eight_k_monster):
    result = eight_k_monster
    assert result["parsed"]["audio"]["maxChannels"] == 8
    assert "FL/FR" in result["parsed"]["speakers"]
    assert "LFE1" in result["parsed"]["speakers"]
    assert "FC" in result["parsed"]["speakers"]
    assert "BL/BR" in result["parsed"]["speakers"]
    assert "LS/RS" in result["parsed"]["speakers"]


def test_group14_hdr_bt2020(eight_k_monster):
    result = eight_k_monster
    eotfs = result["parsed"]["hdr"]["eotfs"]
    assert any("SMPTE ST2084" in e for e in eotfs)
    assert any("BT2020" in c for c in result["parsed"]["colorimetry"])


def test_group14_valid_checksums(eight_k_monster):
    checksums = verify_checksums(eight_k_monster["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# END

# ============================================================================
# Test Group 15: Extreme – Maximum DisplayID Stress
# ============================================================================
@pytest.fixture
def dispid_stress():
    return generate_and_decode({
        "displayName": "DispIDStress",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [
            {"width": 2560, "height": 1440, "rates": [240]},
            {"width": 3440, "height": 1440, "rates": [240]},
            {"width": 3840, "height": 2160, "rates": [144, 240]},
            {"width": 3840, "height": 1600, "rates": [240]},
            {"width": 5120, "height": 2160, "rates": [144]},
            {"width": 5120, "height": 2880, "rates": [120]},
            {"width": 3456, "height": 2234, "rates": [240]},
        ],
    })


def test_group15_conformity(dispid_stress):
    result = dispid_stress
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group15_no_inherent_warnings(dispid_stress):
    result = dispid_stress
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group15_displayid_blocks_needed(dispid_stress):
    result = dispid_stress
    assert result["classification"].needs_display_id is True
    assert len(result["classification"].display_id_modes) >= 6


def test_group15_multiple_displayid_extension_blocks(dispid_stress):
    result = dispid_stress
    block_count = len(result["binary"]) // 128
    assert block_count >= 5


def test_group15_high_clock_timings_in_output(dispid_stress):
    result = dispid_stress
    text = result["decode"]["text"]
    assert re.search(r"2560x1440\s+239\.\d+\s*Hz", text)
    assert re.search(r"3440x1440\s+239\.\d+\s*Hz", text)
    assert re.search(r"3840x2160\s+143\.\d+\s*Hz", text)
    assert re.search(r"3840x2160\s+239\.\d+\s*Hz", text)
    assert re.search(r"3456x2234\s+239\.\d+\s*Hz", text)


def test_group15_valid_checksums(dispid_stress):
    checksums = verify_checksums(dispid_stress["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# ============================================================================
# Test Group 16: Extreme – Tiny Resolution at 360Hz
# ============================================================================
def test_group16_640x480_360_hz_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [{"width": 640, "height": 480, "rates": [360]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []
    has_360 = any(
        d["width"] == 640 and d["height"] == 480 and abs(d["refresh"] - 360) < 2
        for d in result["parsed"]["dtds"]
    )
    assert has_360
    checksums = verify_checksums(result["binary"])
    for cs in checksums:
        assert cs["valid"] is True


def test_group16_800x600_360_hz_dp():
    result = generate_and_decode({
        "iface": "DisplayPort",
        "colorDepth": 8,
        "modes": [{"width": 800, "height": 600, "rates": [360]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []
    has_360 = any(
        d["width"] == 800 and d["height"] == 600 and abs(d["refresh"] - 360) < 2
        for d in result["parsed"]["dtds"]
    )
    assert has_360
    checksums = verify_checksums(result["binary"])
    for cs in checksums:
        assert cs["valid"] is True


def test_group16_1024x768_360_hz_hdmi():
    result = generate_and_decode({
        "iface": "HDMI",
        "colorDepth": 8,
        "modes": [{"width": 1024, "height": 768, "rates": [360]}],
    })
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []
    has_360 = any(
        d["width"] == 1024 and d["height"] == 768 and abs(d["refresh"] - 360) < 2
        for d in result["parsed"]["dtds"]
    )
    assert has_360
    checksums = verify_checksums(result["binary"])
    for cs in checksums:
        assert cs["valid"] is True



# ============================================================================
# Test Group 17: Extreme – DP Massive Mode List
# ============================================================================
@pytest.fixture
def dp_massive():
    return generate_and_decode({
        "displayName": "DPMassive",
        "mfgId": "TST",
        "iface": "DisplayPort",
        "colorDepth": 10,
        "hdr": True,
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60, 120, 144, 240]},
            {"width": 2560, "height": 1440, "rates": [60, 120, 144, 240]},
            {"width": 1920, "height": 1080, "rates": [60, 120, 144, 240, 360]},
            {"width": 1280, "height": 720, "rates": [60, 120, 240, 360]},
            {"width": 2560, "height": 1080, "rates": [60, 120, 144]},
            {"width": 3440, "height": 1440, "rates": [60, 120, 144]},
            {"width": 1920, "height": 1200, "rates": [60, 120]},
            {"width": 2560, "height": 1600, "rates": [60, 120]},
        ],
    })


def test_group17_conformity(dp_massive):
    result = dp_massive
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group17_no_inherent_warnings(dp_massive):
    result = dp_massive
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group17_edid_version_1_4(dp_massive):
    result = dp_massive
    assert result["parsed"]["version"] == "1.4"


def test_group17_many_blocks(dp_massive):
    result = dp_massive
    block_count = len(result["binary"]) // 128
    assert block_count >= 4


def test_group17_hdr_present(dp_massive):
    result = dp_massive
    assert result["parsed"]["hdr"] is not None
    assert any("BT2020" in c for c in result["parsed"]["colorimetry"])


def test_group17_10bpc_color_depth(dp_massive):
    result = dp_massive
    assert result["parsed"]["colorDepth"] == 10


def test_group17_valid_checksums(dp_massive):
    checksums = verify_checksums(dp_massive["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# ============================================================================
# Test Group 18: Extreme – Cinema Rates and PAL Rates
# ============================================================================
@pytest.fixture
def cinema_rates():
    return generate_and_decode({
        "displayName": "CinemaRates",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 8,
        "audio": "stereo",
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60, 24, 25, 30, 48, 50]},
            {"width": 1920, "height": 1080, "rates": [60, 24, 25, 30, 50]},
            {"width": 1280, "height": 720, "rates": [60, 50]},
        ],
    })


def test_group18_conformity(cinema_rates):
    result = cinema_rates
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group18_no_inherent_warnings(cinema_rates):
    result = cinema_rates
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group18_vics_all_cinema_pal(cinema_rates):
    result = cinema_rates
    vics = result["parsed"]["vics"]
    assert 93 in vics
    assert 94 in vics
    assert 95 in vics
    assert 96 in vics
    assert 97 in vics
    assert 32 in vics
    assert 33 in vics
    assert 34 in vics
    assert 31 in vics
    assert 16 in vics
    assert 19 in vics
    assert 4 in vics


def test_group18_4k48_vic_114(cinema_rates):
    assert 114 in cinema_rates["parsed"]["vics"]


def test_group18_valid_checksums(cinema_rates):
    checksums = verify_checksums(cinema_rates["binary"])
    for cs in checksums:
        assert cs["valid"] is True



# ============================================================================
# Test Group 19: Extreme – 5K and 8K DisplayPort
# ============================================================================
@pytest.fixture
def five_k_eight_k_dp():
    return generate_and_decode({
        "displayName": "5K8KDP",
        "mfgId": "TST",
        "iface": "DisplayPort",
        "colorDepth": 10,
        "hdr": True,
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60, 144]},
            {"width": 5120, "height": 2880, "rates": [60, 120]},
        ],
    })


def test_group19_conformity(five_k_eight_k_dp):
    result = five_k_eight_k_dp
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group19_no_inherent_warnings(five_k_eight_k_dp):
    result = five_k_eight_k_dp
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group19_displayid_required(five_k_eight_k_dp):
    result = five_k_eight_k_dp
    assert result["classification"].needs_display_id is True


def test_group19_5k_timings_in_output(five_k_eight_k_dp):
    result = five_k_eight_k_dp
    text = result["decode"]["text"]
    assert "5120x2880" in text
    assert "3840x2160" in text


def test_group19_multi_block_edid(five_k_eight_k_dp):
    result = five_k_eight_k_dp
    block_count = len(result["binary"]) // 128
    assert block_count >= 3


def test_group19_valid_checksums(five_k_eight_k_dp):
    checksums = verify_checksums(five_k_eight_k_dp["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# ============================================================================
# Test Group 20: Extreme – Mixed VIC + Custom + DisplayID Kitchen Sink
# ============================================================================
@pytest.fixture
def mega_mix():
    return generate_and_decode({
        "displayName": "MegaMix",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 12,
        "hdr": True,
        "audio": "surround71",
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60, 120]},
            {"width": 1920, "height": 1080, "rates": [60, 120, 24]},
            {"width": 1280, "height": 720, "rates": [60]},
            {"width": 2560, "height": 1440, "rates": [60, 120, 144]},
            {"width": 3440, "height": 1440, "rates": [60, 120]},
            {"width": 1920, "height": 1200, "rates": [60]},
            {"width": 2560, "height": 1080, "rates": [60, 144]},
            {"width": 3840, "height": 2160, "rates": [144, 240]},
            {"width": 2560, "height": 1440, "rates": [240]},
            {"width": 5120, "height": 2880, "rates": [120]},
        ],
    })


def test_group20_conformity(mega_mix):
    result = mega_mix
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group20_no_inherent_warnings(mega_mix):
    result = mega_mix
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group20_all_three_mode_categories(mega_mix):
    result = mega_mix
    assert len(result["classification"].vic_modes) > 0
    assert len(result["classification"].dtd_modes) > 0
    assert len(result["classification"].display_id_modes) > 0


def test_group20_vics_for_standard_modes(mega_mix):
    result = mega_mix
    assert 97 in result["parsed"]["vics"]
    assert 118 in result["parsed"]["vics"]
    assert 16 in result["parsed"]["vics"]
    assert 63 in result["parsed"]["vics"]
    assert 32 in result["parsed"]["vics"]
    assert 4 in result["parsed"]["vics"]


def test_group20_custom_resolutions_in_dtds(mega_mix):
    result = mega_mix
    dtds = result["parsed"]["dtds"]
    assert any(d["width"] == 2560 and d["height"] == 1440 and abs(d["refresh"] - 60) < 1 for d in dtds)
    assert any(d["width"] == 3440 and d["height"] == 1440 and abs(d["refresh"] - 60) < 1 for d in dtds)
    assert any(d["width"] == 1920 and d["height"] == 1200 and abs(d["refresh"] - 60) < 1 for d in dtds)


def test_group20_displayid_timings_for_extreme_clocks(mega_mix):
    result = mega_mix
    text = result["decode"]["text"]
    assert re.search(r"3840x2160\s+239\.\d+\s*Hz", text)
    assert re.search(r"2560x1440\s+239\.\d+\s*Hz", text)
    assert "5120x2880" in text


def test_group20_12bpc_hdr_frl_71(mega_mix):
    result = mega_mix
    assert result["parsed"]["hdmi"]["dc36bit"] is True
    assert result["parsed"]["hdmi"]["dc30bit"] is True
    assert result["parsed"]["hdr"] is not None
    assert result["classification"].needs_frl is True
    assert result["parsed"]["audio"]["maxChannels"] == 8
    assert "LS/RS" in result["parsed"]["speakers"]


def test_group20_large_multi_block_edid(mega_mix):
    result = mega_mix
    block_count = len(result["binary"]) // 128
    assert block_count >= 6
    checksums = verify_checksums(result["binary"])
    for cs in checksums:
        assert cs["valid"] is True



# ============================================================================
# Test Group 21: DCI 4K (4096x2160) – all VICs (98-102, 218, 219)
# ============================================================================
@pytest.fixture
def dci_4k():
    return generate_and_decode({
        "displayName": "DCI4KTest",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 10,
        "hdr": True,
        "audio": "stereo",
        "modes": [
            {"width": 1920, "height": 1080, "rates": [60]},
            {"width": 4096, "height": 2160, "rates": [60, 50, 30, 25, 24, 100, 120]},
        ],
    })


def test_group21_conformity(dci_4k):
    result = dci_4k
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group21_no_inherent_warnings(dci_4k):
    result = dci_4k
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group21_all_dci_4k_vics(dci_4k):
    result = dci_4k
    vics = result["parsed"]["vics"]
    assert 98 in vics
    assert 99 in vics
    assert 100 in vics
    assert 101 in vics
    assert 102 in vics
    assert 218 in vics
    assert 219 in vics


def test_group21_all_vic_modes_classified(dci_4k):
    result = dci_4k
    assert len(result["classification"].vic_modes) == 8
    assert len(result["classification"].display_id_modes) == 0


def test_group21_frl_needed(dci_4k):
    result = dci_4k
    assert result["classification"].needs_frl is True
    assert result["classification"].frl_level >= 1


def test_group21_valid_checksums(dci_4k):
    checksums = verify_checksums(dci_4k["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# ============================================================================
# Test Group 22: 5K UltraWide (5120x2160) – all VICs (121-127, 193)
# ============================================================================
@pytest.fixture
def five_k_uw():
    return generate_and_decode({
        "displayName": "5KUWTest",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 10,
        "hdr": True,
        "audio": "stereo",
        "modes": [
            {"width": 1920, "height": 1080, "rates": [60]},
            {"width": 5120, "height": 2160, "rates": [24, 25, 30, 48, 50, 60, 100, 120]},
        ],
    })


def test_group22_conformity(five_k_uw):
    result = five_k_uw
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group22_no_inherent_warnings(five_k_uw):
    result = five_k_uw
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group22_all_5k_vics(five_k_uw):
    result = five_k_uw
    vics = result["parsed"]["vics"]
    assert 121 in vics
    assert 122 in vics
    assert 123 in vics
    assert 124 in vics
    assert 125 in vics
    assert 126 in vics
    assert 127 in vics
    assert 193 in vics


def test_group22_all_vic_modes_classified(five_k_uw):
    result = five_k_uw
    assert len(result["classification"].vic_modes) == 9
    assert len(result["classification"].display_id_modes) == 0


def test_group22_frl_needed(five_k_uw):
    result = five_k_uw
    assert result["classification"].needs_frl is True
    assert result["classification"].frl_level >= 1


def test_group22_valid_checksums(five_k_uw):
    checksums = verify_checksums(five_k_uw["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# ============================================================================
# Test Group 23: 8K all rates (7680x4320) – VICs 194-201
# ============================================================================
@pytest.fixture
def eight_k_all_rates():
    return generate_and_decode({
        "displayName": "8KAllRate",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 10,
        "hdr": True,
        "audio": "stereo",
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60]},
            {"width": 7680, "height": 4320, "rates": [24, 25, 30, 48, 50, 60, 100, 120]},
        ],
    })


def test_group23_conformity(eight_k_all_rates):
    result = eight_k_all_rates
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group23_no_inherent_warnings(eight_k_all_rates):
    result = eight_k_all_rates
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group23_all_8k_vics(eight_k_all_rates):
    result = eight_k_all_rates
    vics = result["parsed"]["vics"]
    assert 194 in vics
    assert 195 in vics
    assert 196 in vics
    assert 197 in vics
    assert 198 in vics
    assert 199 in vics
    assert 200 in vics
    assert 201 in vics


def test_group23_4k60_vic_present(eight_k_all_rates):
    assert 97 in eight_k_all_rates["parsed"]["vics"]


def test_group23_all_8k_modes_classified(eight_k_all_rates):
    result = eight_k_all_rates
    assert len(result["classification"].vic_modes) == 9
    assert len(result["classification"].display_id_modes) == 0


def test_group23_max_frl_level_6(eight_k_all_rates):
    result = eight_k_all_rates
    assert result["classification"].needs_frl is True
    assert result["classification"].frl_level == 6


def test_group23_valid_checksums(eight_k_all_rates):
    checksums = verify_checksums(eight_k_all_rates["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# ============================================================================
# Test Group 24: 4K@100 Hz – VIC 117
# ============================================================================
@pytest.fixture
def four_k_100():
    return generate_and_decode({
        "displayName": "4K100Test",
        "mfgId": "TST",
        "iface": "HDMI",
        "colorDepth": 10,
        "audio": "stereo",
        "modes": [
            {"width": 3840, "height": 2160, "rates": [60, 100]},
        ],
    })


def test_group24_conformity(four_k_100):
    result = four_k_100
    assert result["parsed"]["conformity"] == "PASS"
    assert len(result["decode"]["fails"]) == 0


def test_group24_no_inherent_warnings(four_k_100):
    result = four_k_100
    assert filter_inherent_warnings(result["decode"]["warnings"]) == []


def test_group24_vic_117_present(four_k_100):
    assert 117 in four_k_100["parsed"]["vics"]


def test_group24_vic_97_present(four_k_100):
    assert 97 in four_k_100["parsed"]["vics"]


def test_group24_4k100_classified_as_vic_mode(four_k_100):
    result = four_k_100
    assert len(result["classification"].vic_modes) == 2
    assert len(result["classification"].display_id_modes) == 0


def test_group24_frl_needed(four_k_100):
    result = four_k_100
    assert result["classification"].needs_frl is True
    assert result["classification"].frl_level >= 1


def test_group24_valid_checksums(four_k_100):
    checksums = verify_checksums(four_k_100["binary"])
    for cs in checksums:
        assert cs["valid"] is True


# END
