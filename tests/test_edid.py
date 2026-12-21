"""Tests for src/edid_generator/edid.py — EdidVersion, ColorDepth, DisplayInterface."""

from datetime import datetime

import pytest
from edid_generator.edid import EdidVersion, ColorDepth, DisplayInterface


# ---------------------------------------------------------------------------
# Brief's verbatim test functions
# ---------------------------------------------------------------------------

def test_edid_version_from_interface():
    assert EdidVersion.from_interface("HDMI").minor == 3
    assert EdidVersion.from_interface("DisplayPort").minor == 4
    with pytest.raises(ValueError):
        EdidVersion.from_interface("VGA")


def test_colordepth_encode():
    assert ColorDepth.from_bpc(10).encode_video_input_bits() == 0b011
    with pytest.raises(ValueError):
        ColorDepth.from_bpc(11)


def test_displayinterface_encode():
    assert DisplayInterface("HDMI").encode_video_input_bits() == 0b0010
    assert DisplayInterface("DisplayPort").encode_video_input_bits() == 0b0101


# ---------------------------------------------------------------------------
# EdidVersion: name, eq, lt, frozen
# ---------------------------------------------------------------------------

class TestEdidVersion:

    def test_hdmi_minor_and_name(self):
        v = EdidVersion.from_interface("HDMI")
        assert v.minor == 3
        assert v.name == "1.3"

    def test_dp_minor_and_name(self):
        v = EdidVersion.from_interface("DisplayPort")
        assert v.minor == 4
        assert v.name == "1.4"

    def test_eq(self):
        a = EdidVersion(minor=3)
        b = EdidVersion(minor=3)
        c = EdidVersion(minor=4)
        assert a == b
        assert a != c
        assert a != "1.3"

    def test_lt(self):
        v13 = EdidVersion(minor=3)
        v14 = EdidVersion(minor=4)
        assert v13 < v14
        assert not (v14 < v13)
        assert v13 <= v14
        assert v14 > v13

    def test_invalid_from_interface(self):
        for iface in ("VGA", "", "HDMI-D", "dvi"):
            with pytest.raises(ValueError):
                EdidVersion.from_interface(iface)

    def test_frozen_immutable(self):
        v = EdidVersion.from_interface("HDMI")
        with pytest.raises(AttributeError):
            v.minor = 4  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# ColorDepth: all bpc values, frozen, from_bpc, encode
# ---------------------------------------------------------------------------

class TestColorDepth:

    @pytest.mark.parametrize("bpc,expected_bits", [
        (6,  0b001),
        (8,  0b010),
        (10, 0b011),
        (12, 0b100),
    ])
    def test_all_bpc_values(self, bpc: int, expected_bits: int):
        cd = ColorDepth.from_bpc(bpc)
        assert cd.bpc == bpc
        assert cd.encode_video_input_bits() == expected_bits

    def test_invalid_bpc_values(self):
        for bpc in (0, 1, 5, 7, 11, 14, 16, -1):
            with pytest.raises(ValueError):
                ColorDepth.from_bpc(bpc)

    def test_frozen_immutable(self):
        cd = ColorDepth.from_bpc(8)
        with pytest.raises(AttributeError):
            cd.bpc = 10  # type: ignore[attr-defined]

    def test_eq(self):
        a = ColorDepth.from_bpc(8)
        b = ColorDepth.from_bpc(8)
        c = ColorDepth.from_bpc(10)
        assert a == b
        assert a != c


# ---------------------------------------------------------------------------
# DisplayInterface: name, encode, edid_version, frozen
# ---------------------------------------------------------------------------

class TestDisplayInterface:

    def test_hdmi_name_and_encode(self):
        di = DisplayInterface("HDMI")
        assert di.name == "HDMI"
        assert di.encode_video_input_bits() == 0b0010

    def test_dp_name_and_encode(self):
        di = DisplayInterface("DisplayPort")
        assert di.name == "DisplayPort"
        assert di.encode_video_input_bits() == 0b0101

    def test_invalid_interface(self):
        for iface in ("VGA", "DVI", "", "USB-C"):
            with pytest.raises(ValueError):
                DisplayInterface(iface)

    def test_edid_version_none_returns_default(self):
        hdmi = DisplayInterface("HDMI")
        result = hdmi.edid_version(None)
        assert result.minor == 3

    def test_edid_version_passed_version_returns_it(self):
        hdmi = DisplayInterface("HDMI")
        custom = EdidVersion(minor=3)
        result = hdmi.edid_version(custom)
        assert result is custom

    def test_edid_version_dp_returns_default(self):
        dp = DisplayInterface("DisplayPort")
        result = dp.edid_version(None)
        assert result.minor == 4

    def test_frozen_immutable(self):
        di = DisplayInterface("HDMI")
        with pytest.raises(AttributeError):
            di.name = "VGA"  # type: ignore[attr-defined]

    def test_eq(self):
        a = DisplayInterface("HDMI")
        b = DisplayInterface("HDMI")
        c = DisplayInterface("DisplayPort")
        assert a == b
        assert a != c


# ---------------------------------------------------------------------------
# Task 9 — Base block and week/year unit tests
# ---------------------------------------------------------------------------

import pytest

from edid_generator.timing import compute_timing
from edid_generator.encoding.base_block import build_base_block
from edid_generator.classification import classify_modes


@pytest.fixture
def _state_hdmi():
    return {
        "displayName": "Custom",
        "mfgId": "LNX",
        "iface": "HDMI",
        "colorDepth": 8,
        "dpi": 96,
        "hdr": False,
        "audio": None,
    }


@pytest.fixture
def _state_dp():
    return {
        "displayName": "Custom",
        "mfgId": "LNX",
        "iface": "DisplayPort",
        "colorDepth": 8,
        "dpi": 96,
        "hdr": False,
        "audio": None,
    }


def test_week_year_injection(_state_hdmi):
    """Week/year byte 16-17 must match the JS formula for a fixed date.

    For 2026-12-21: 2026-01-01 is Thursday (JS getDay=4),
    days_since = 354 (0-indexed),
    ceil((354+4+1)/7) = ceil(51.28) = 52.  NOT 51.
    """
    fixed = datetime(2026, 12, 21)
    dt = compute_timing(1920, 1080, 60)
    cls = classify_modes([dt], 8)
    block = build_base_block(_state_hdmi, [dt], 0, [dt], cls, now=fixed)
    assert block[16] == 52
    assert block[17] == 36  # 2026 - 1990


def test_version_hdmi_vs_dp(_state_hdmi, _state_dp):
    """HDMI → EDID 1.3 (byte 19 = 3); DisplayPort → 1.4 (byte 19 = 4)."""
    dt = compute_timing(1920, 1080, 60)
    cls = classify_modes([dt], 8)
    fixed = datetime(2026, 12, 21)

    block_hdmi = build_base_block(_state_hdmi, [dt], 0, [dt], cls, now=fixed)
    assert block_hdmi[18] == 1
    assert block_hdmi[19] == 3  # HDMI → 1.3

    block_dp = build_base_block(_state_dp, [dt], 0, [dt], cls, now=fixed)
    assert block_dp[19] == 4  # DisplayPort → 1.4


def test_descriptor_layout_hdmi_single_timing(_state_hdmi):
    """HDMI single timing → DTD at 54, range at 72, name at 90, serial at 108.

    Tags: DTD has no tag field; range tag=0xFD at offset+3, name tag=0xFC,
    serial tag=0xFF.
    """
    dt = compute_timing(1920, 1080, 60)
    cls = classify_modes([dt], 8)
    fixed = datetime(2026, 12, 21)
    block = build_base_block(_state_hdmi, [dt], 0, [dt], cls, now=fixed)
    # DTD at 54 (18 bytes, no embedded tag)
    # Range limits at 72, tag 0xFD at 72+3=75
    assert block[72 + 3] == 0xFD
    # Display name at 90, tag 0xFC at 90+3=93
    assert block[90 + 3] == 0xFC
    # Serial at 108, tag 0xFF at 108+3=111
    assert block[108 + 3] == 0xFF


def test_descriptor_layout_dp_2_timings_0_ext():
    """DP with 2 timings, 0 extensions → DTD1 at 54, DTD2 at 72, range at 90, name at 108."""
    state = {
        "displayName": "Custom",
        "mfgId": "LNX",
        "iface": "DisplayPort",
        "colorDepth": 8,
        "dpi": 96,
        "hdr": False,
        "audio": None,
    }
    dt1 = compute_timing(2560, 1440, 60)
    dt2 = compute_timing(2560, 1440, 120)
    cls = classify_modes([dt1, dt2], 8)
    fixed = datetime(2026, 12, 21)
    block = build_base_block(state, [dt1, dt2], 0, [dt1, dt2], cls, now=fixed)
    # DTD1 at 54 (no embedded tag)
    # DTD2 at 72 (no embedded tag)
    # Range limits at 90, tag 0xFD at 90+3=93
    assert block[90 + 3] == 0xFD
    # Display name at 108, tag 0xFC at 108+3=111
    assert block[108 + 3] == 0xFC
