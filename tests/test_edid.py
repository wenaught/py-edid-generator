"""Tests for src/edid_generator/edid.py — EdidVersion, ColorDepth, DisplayInterface."""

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
