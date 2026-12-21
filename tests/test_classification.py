"""Tests for src/edid_generator/classification.py — classify_modes + find_preferred_fallback.

Port of JS `classifyModes` (lib/edid-builder.mjs L33–136) and
`findPreferredFallback` (generate-edid.mjs L19–25).
"""

from dataclasses import FrozenInstanceError

import pytest

from edid_generator.timing import compute_timing
from edid_generator.classification import classify_modes, find_preferred_fallback, Classification


# ---------------------------------------------------------------------------
# test_classify_single_vic_mode  — 1920×1080@60 → VIC 16
# ---------------------------------------------------------------------------

def test_classify_single_vic_mode():
    """1920x1080@60 has VIC 16 → vic_modes has it, preferred_vic=16, fallback_dtd=None."""
    timings = [compute_timing(1920, 1080, 60)]
    c = classify_modes(timings, 8)
    assert c.preferred_vic == 16
    assert c.needs_display_id is False
    assert c.fallback_dtd is None
    assert len(c.vic_modes) == 1
    assert len(c.dtd_modes) == 0
    assert len(c.display_id_modes) == 0


# ---------------------------------------------------------------------------
# test_vic1_auto_add  — VIC 1 always in all_vics even when no VIC 1 mode exists
# ---------------------------------------------------------------------------

def test_vic1_auto_add():
    """VIC 1 is auto-added even when the timing matches other VICs."""
    # 720x480@60 matches VIC 2 and VIC 3 in VIC_TABLE
    timings = [compute_timing(720, 480, 60)]
    c = classify_modes(timings, 8)
    assert 1 in c.all_vics
    # 720x480@60 has VICs 2 and 3, VIC 1 auto-added
    # lead_vic = 2 (first non-1), ordering: [2, sorted(1,3)]
    assert c.all_vics == (2, 1, 3)


# ---------------------------------------------------------------------------
# test_vic_modes_vics_are_tuples  — deep-freeze: vic_modes.vics is tuple
# ---------------------------------------------------------------------------

def test_vic_modes_vics_are_tuples():
    """vic_modes entries store 'vics' as tuple, not list — immune to .append()."""
    timings = [compute_timing(1920, 1080, 60)]
    c = classify_modes(timings, 8)
    vic_mode = c.vic_modes[0]
    assert isinstance(vic_mode["vics"], tuple)
    # Trying to call .append() on a tuple raises AttributeError, not FrozenInstanceError
    # but the point is the list cannot be mutated in place (no .append/.remove/.extend)
    assert not hasattr(vic_mode["vics"], "append")


# ---------------------------------------------------------------------------
# test_lead_vic_ordering  — first non-1 VIC leads when preferred is not VIC-matched
# ---------------------------------------------------------------------------

def test_lead_vic_ordering():
    """Multiple VICs → first non-1 leads when preferred timing has no VIC match."""
    # 3440x1440@60 has no VIC → goes to dtd_modes
    # 1920x1080@60 has VIC 16
    timings = [
        compute_timing(3440, 1440, 60),   # DTD (no VIC match)
        compute_timing(1920, 1080, 60),   # VIC 16
    ]
    c = classify_modes(timings, 8)
    # preferred timing (first) has no VIC → preferred_vic is None
    assert c.preferred_vic is None
    # lead_vic = first non-1 VIC from vicModes → 16
    # all_vics = [16, 1] ordered as [lead, sorted rest]
    assert c.all_vics == (16, 1)


# ---------------------------------------------------------------------------
# test_preferred_vic_none_when_first_timing_is_dtd
# ---------------------------------------------------------------------------

def test_preferred_vic_none_when_first_timing_is_dtd():
    """When the first timing is a DTD-mode (no VIC match), preferred_vic is None."""
    timings = [
        compute_timing(3440, 1440, 60),   # DTD — no VIC
    ]
    c = classify_modes(timings, 8)
    assert c.preferred_vic is None
    assert len(c.dtd_modes) == 1


# ---------------------------------------------------------------------------
# test_classify_dtd_vs_displayid_split  — DTD and DisplayID branches
# ---------------------------------------------------------------------------

def test_classify_dtd_vs_displayid_split():
    """3440x1440@60 is DTD-mode (no VIC match, pixelClockKhz=319750 <= 655350).
    A non-VIC timing above the DTD ceiling lands in display_id_modes.

    We need a resolution that has no VIC match AND produces pixelClockKhz > 655350.
    Use 6400x4800@60: no VIC in table, CVT-RB clock exceeds DTD limit.
    """
    timing_3440 = compute_timing(3440, 1440, 60)

    # Verify 3440x1440 fits in DTD range
    assert timing_3440["pixelClockKhz"] <= 655350, "3440x1440 should be DTD-range"

    # 3440x1440@60 has no VIC → goes to dtd_modes
    timings = [timing_3440]
    c = classify_modes(timings, 8)
    assert len(c.dtd_modes) == 1
    assert len(c.vic_modes) == 0
    assert len(c.display_id_modes) == 0


# ---------------------------------------------------------------------------
# test_displayid_modes_populated  — non-VIC timing above DTD limit → display_id
# ---------------------------------------------------------------------------

def test_displayid_modes_populated():
    """A non-VIC timing above 655350 kHz must land in display_id_modes."""
    # 6400x4800@60: no VIC in table, verify clock > 655350
    timing_large = compute_timing(6400, 4800, 60)
    assert timing_large["pixelClockKhz"] > 655350, (
        f"Expected pixelClockKhz > 655350, got {timing_large['pixelClockKhz']}"
    )

    timings = [timing_large]
    c = classify_modes(timings, 8)
    assert len(c.display_id_modes) == 1
    assert c.needs_display_id is True


# ---------------------------------------------------------------------------
# test_empty_input  — empty all_timings handled gracefully
# ---------------------------------------------------------------------------

def test_empty_input():
    """classify_modes([], 8) must not raise; all_vics == (1,), needs_frl False, etc.

    Note: max_vic_clock_khz == 25175 because VIC 1 is always in all_vics,
    and VIC_TABLE[1].clockKhz is 25175.
    """
    c = classify_modes([], 8)
    assert c.all_vics == (1,)
    assert c.vic_modes == []
    assert c.dtd_modes == []
    assert c.display_id_modes == []
    assert c.preferred_vic is None
    # VIC 1 is always present; its clockKhz is 25175
    assert c.max_vic_clock_khz == 25175
    assert c.needs_frl is False
    assert c.frl_level == 0
    assert c.needs_display_id is False
    assert c.fallback_dtd is None


# ---------------------------------------------------------------------------
# test_max_vic_clock_khz  — correct max from VIC_TABLE
# ---------------------------------------------------------------------------

def test_max_vic_clock_khz():
    """max_vic_clock_khz is the max clockKhz from VIC_TABLE across all_vics."""
    # 8K@60 → VIC 199, clockKhz=2376000
    timings = [compute_timing(7680, 4320, 60)]
    c = classify_modes(timings, 8)
    # VIC 199 clock = 2376000, VIC 1 clock = 25175 → max is 2376000
    assert c.max_vic_clock_khz == 2376000


# ---------------------------------------------------------------------------
# test_frl_not_needed_for_1080p60_8bpc
# ---------------------------------------------------------------------------

def test_frl_not_needed_for_1080p60_8bpc():
    """1080p60@8bpc → tmds_bandwidth_mhz = 148.5 * 1 = 148.5, not > 600."""
    timings = [compute_timing(1920, 1080, 60)]
    c = classify_modes(timings, 8)
    assert c.needs_frl is False
    assert c.frl_level == 0


# ---------------------------------------------------------------------------
# test_frl_threshold_forces_level  — high-res forces FRL
# ---------------------------------------------------------------------------

def test_frl_threshold_forces_level():
    """A high-bandwidth config triggers needs_frl and finds an FRL level."""
    # 4K@120@12bpc: pixelClockKhz=1188000, maxClock=1188 MHz, bpc=12
    # requiredGbps = 1188 * 12 * 3 / 1000 = 42.768
    # tmdsBandwidth = 1188 * (12/8) = 1782 > 600 → needs_frl
    timings = [compute_timing(3840, 2160, 120)]
    c = classify_modes(timings, 12)
    assert c.needs_frl is True
    assert c.frl_level > 0
    # Level 5: 40 Gbps, Level 6: 48 Gbps
    # required 42.768 → Level 6 (bandwidth 48 >= 42.768)
    assert c.frl_level == 6


# ---------------------------------------------------------------------------
# test_frl_level_6_cap  — required > level 6 bandwidth → still level 6
# ---------------------------------------------------------------------------

def test_frl_level_6_cap():
    """When required_gbps exceeds all FRL_LEVELS, cap at level 6."""
    # 8K@120@12bpc: pixelClockKhz=4302250 (CVT-RB)
    # maxClock=4302 MHz, bpc=12
    # requiredGbps = 4302 * 12 * 3 / 1000 = 154.872
    # No FRL level has bandwidth >= 154 → frlLevel should be 6 (cap)
    timings = [compute_timing(7680, 4320, 120)]
    c = classify_modes(timings, 12)
    assert c.needs_frl is True
    assert c.frl_level == 6


# ---------------------------------------------------------------------------
# test_fallback_preferred  — find_preferred_fallback returns a valid timing
# ---------------------------------------------------------------------------

def test_fallback_preferred():
    """find_preferred_fallback(3840, 2160) returns timing with pixelClockKhz <= 655350.

    CVT-RB for 4K@60 produces ~533250 kHz which fits in DTD range.
    """
    fb = find_preferred_fallback(3840, 2160)
    assert fb is not None
    assert fb["pixelClockKhz"] <= 655350
    assert fb["width"] == 3840
    assert fb["height"] == 2160


# ---------------------------------------------------------------------------
# test_fallback_none_for_extreme  — 15360×8640 returns None
# ---------------------------------------------------------------------------

def test_fallback_none_for_extreme():
    """15360×8640 is so extreme that no rate yields pixelClockKhz <= 655350."""
    result = find_preferred_fallback(15360, 8640)
    assert result is None


# ---------------------------------------------------------------------------
# test_all_vics_immutable  — frozen dataclass raises on mutation
# ---------------------------------------------------------------------------

def test_all_vics_immutable():
    """Classification is frozen; mutating all_vics raises."""
    timings = [compute_timing(1920, 1080, 60)]
    c = classify_modes(timings, 8)
    # all_vics is a tuple (no .clear()), but the frozen dataclass also
    # prevents reassignment of the attribute itself
    with pytest.raises(FrozenInstanceError):
        c.all_vics = (1,)  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# test_frozen_instance_error_not_generic_exception
# ---------------------------------------------------------------------------

def test_frozen_instance_error_not_generic_exception():
    """Mutation on Classification raises FrozenInstanceError, not arbitrary Exception."""
    timings = [compute_timing(1920, 1080, 60)]
    c = classify_modes(timings, 8)
    with pytest.raises(FrozenInstanceError):
        c.needs_frl = True  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# test_fallback_dtd_enrichment  — fallback DTD gets width/height set
# ---------------------------------------------------------------------------

def test_fallback_dtd_enrichment():
    """fallback_dtd timing is enriched with width/height from the preferred timing.

    Use 5120x2160@60: CVT-RB produces pixelClockKhz > 655350 (too large for DTD),
    but 5120x2160@48 fits. The fallback_dtd should be the @48 timing enriched
    with width/height from the preferred (original) timing.
    """
    # Verify: 5120x2160@60 via CVT-RB exceeds DTD limit
    timing_60 = compute_timing(5120, 2160, 60)
    assert timing_60["pixelClockKhz"] > 655350, (
        f"5120x2160@60 clock={timing_60['pixelClockKhz']} should exceed DTD limit"
    )

    timings = [timing_60]
    c = classify_modes(timings, 8)
    assert c.fallback_dtd is not None, (
        "fallback_dtd should be computed when preferred exceeds DTD limit"
    )
    assert c.fallback_dtd["width"] == 5120
    assert c.fallback_dtd["height"] == 2160
    assert c.fallback_dtd["pixelClockKhz"] <= 655350


# ---------------------------------------------------------------------------
# test_fallback_dtd_none_when_preferred_fits_dtd
# ---------------------------------------------------------------------------

def test_fallback_dtd_none_when_preferred_fits_dtd():
    """When preferred timing fits within DTD limit, fallback_dtd is None."""
    timings = [compute_timing(1920, 1080, 60)]
    c = classify_modes(timings, 8)
    assert c.fallback_dtd is None


# ---------------------------------------------------------------------------
# test_classification_is_frozen_dataclass
# ---------------------------------------------------------------------------

def test_classification_is_frozen_dataclass():
    """Classification instances are frozen dataclass instances."""
    timings = [compute_timing(1920, 1080, 60)]
    c = classify_modes(timings, 8)
    assert isinstance(c, Classification)
    with pytest.raises(FrozenInstanceError):
        c.preferred_vic = 99  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# test_classification_fields_present
# ---------------------------------------------------------------------------

def test_classification_fields_present():
    """Classification has all expected fields from the JS spec."""
    timings = [compute_timing(1920, 1080, 60)]
    c = classify_modes(timings, 8)
    assert hasattr(c, "vic_modes")
    assert hasattr(c, "dtd_modes")
    assert hasattr(c, "display_id_modes")
    assert hasattr(c, "all_vics")
    assert hasattr(c, "preferred_vic")
    assert hasattr(c, "max_vic_clock_khz")
    assert hasattr(c, "needs_frl")
    assert hasattr(c, "frl_level")
    assert hasattr(c, "needs_display_id")
    assert hasattr(c, "fallback_dtd")
