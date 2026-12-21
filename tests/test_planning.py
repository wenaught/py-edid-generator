"""Tests for src/edid_generator/planning.py — extension planner, DTD allocation, ordering.

Ports of JS lib/edid-builder.mjs L256–384:
compute_max_tmds_mhz, compute_first_block_dtd_capacity, allocate_dtd_timings,
reorder_all_vics_for_dtd, plan_extensions.

T10 dependency: compute_data_block_size lives in
edid_generator.encoding.cea_extension which doesn't exist until Task 10.
HDMI-dependent plan_extensions tests and any test that triggers
needs_cea_extension=True use ``pytest.importorskip`` to skip until T10.
"""

from dataclasses import FrozenInstanceError

import pytest

from edid_generator.timing import compute_timing
from edid_generator.classification import classify_modes, Classification
from edid_generator.planning import (
    allocate_dtd_timings,
    compute_first_block_dtd_capacity,
    compute_max_tmds_mhz,
    plan_extensions,
    reorder_all_vics_for_dtd,
    _first_block_dtd_capacity_from_data_block_size,
    DtdAllocation,
    ExtensionPlan,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# DTD-only resolutions (no VIC matches in VIC_TABLE) used for DP tests:
#   3440×1440@60 → clock=319750kHz
#   3440×1440@50 → clock=265250kHz
#   2560×1080@60 → clock=181250kHz
#   1920×1200@60 → clock=154000kHz
# Verified: find_matching_vics returns [] for all of these.


def _dp_timings(*resolutions):
    """Build timing dicts for DP-only (no-VIC) resolutions."""
    return [compute_timing(w, h, r) for w, h, r in resolutions]


def _classification(all_timings):
    """Classify timings at 8-bit color depth."""
    return classify_modes(all_timings, 8)


# ---------------------------------------------------------------------------
# test_compute_max_tmds_mhz
# ---------------------------------------------------------------------------


def test_compute_max_tmds_mhz_dp_1080p60_8bpc():
    """DP 1080p60 8bpc: maxClockMhz = (ceil(148500/10000)+1)*10 = 160; ×1.0 = 160.0."""
    timings = _dp_timings((1920, 1080, 60))
    c = _classification(timings)
    result = compute_max_tmds_mhz(timings, 8, c)
    assert result == 160.0


def test_compute_max_tmds_mhz_hdmi_4k60_10bpc():
    """HDMI 4K60 10bpc: maxClockMhz = (ceil(594000/10000)+1)*10 = 610; ×1.25 = 762.5."""
    timings = _dp_timings((3840, 2160, 60))
    c = _classification(timings)
    result = compute_max_tmds_mhz(timings, 10, c)
    assert result == 762.5


def test_compute_max_tmds_mhz_empty_guard():
    """Empty all_timings: maxCvtClockKhz defaults to 0.
    But classification still has max_vic_clock_khz=25175 (VIC 1 always included).
    So maxPixelClockKhz = max(0, 25175) = 25175.
    ceil(25175/10000) = 3, (3+1)*10 = 40, × 8/8 = 40.0.
    """
    c = _classification([])
    result = compute_max_tmds_mhz([], 8, c)
    assert result == 40.0


def test_compute_max_tmds_mhz_combined_cvt_vs_vic():
    """When max VIC clock > max CVT clock, the VIC clock wins."""
    # 3440x1440@60 has CVT clock 319750, no VIC
    # 1920x1080@60 has VIC 16 with clock 148500
    timings = _dp_timings((3440, 1440, 60), (1920, 1080, 60))
    c = _classification(timings)
    # maxVicClockKhz = 148500 (VIC 16), maxCvtClockKhz = 319750
    # maxPixelClockKhz = max(319750, 148500) = 319750
    result = compute_max_tmds_mhz(timings, 8, c)
    # ceil(319750/10000) = ceil(31.975) = 32; (32+1)*10 = 330
    assert result == 330.0


# ---------------------------------------------------------------------------
# test_first_block_dtd_capacity_arithmetic  — private helper
# ---------------------------------------------------------------------------


def test_first_block_dtd_capacity_from_data_block_size_0():
    """data_block_size=0 → (127 - 4) // 18 = 123 // 18 = 6."""
    assert _first_block_dtd_capacity_from_data_block_size(0) == 6


def test_first_block_dtd_capacity_from_data_block_size_100():
    """data_block_size=100 → (127 - 104) // 18 = 23 // 18 = 1."""
    assert _first_block_dtd_capacity_from_data_block_size(100) == 1


def test_first_block_dtd_capacity_from_data_block_size_105():
    """data_block_size=105 → (127 - 109) // 18 = 18 // 18 = 1."""
    assert _first_block_dtd_capacity_from_data_block_size(105) == 1


def test_first_block_dtd_capacity_import_error():
    """compute_first_block_dtd_capacity raises ImportError until Task 10."""
    timings = _dp_timings((3440, 1440, 60))
    c = _classification(timings)
    with pytest.raises(ImportError, match="Task 10"):
        compute_first_block_dtd_capacity({"iface": "DisplayPort"}, None, c)


# ---------------------------------------------------------------------------
# test_reorder_all_vics_for_dtd
# ---------------------------------------------------------------------------


def test_reorder_all_vics_for_dtd_already_first_noop():
    """When dtd_matching_vic is already first, returns a copy unchanged."""
    input_vics = [16, 1]
    result = reorder_all_vics_for_dtd(input_vics, 16)
    assert result == [16, 1]
    assert result is not input_vics  # returns copy, not same object
    # Original list unchanged
    assert input_vics == [16, 1]


def test_reorder_all_vics_for_dtd_none_noop():
    """When dtd_matching_vic is None, returns a copy unchanged."""
    input_vics = [16, 1]
    result = reorder_all_vics_for_dtd(input_vics, None)
    assert result == [16, 1]
    assert result is not input_vics


def test_reorder_all_vics_for_dtd_empty_list():
    """Empty all_vics with None matching vic returns empty list."""
    result = reorder_all_vics_for_dtd([], None)
    assert result == []


def test_reorder_all_vics_for_dtd_reorder():
    """Moves dtd_matching_vic to front, preserves order of remaining."""
    input_vics = [1, 16, 4, 31]
    result = reorder_all_vics_for_dtd(input_vics, 16)
    assert result == [16, 1, 4, 31]
    assert input_vics == [1, 16, 4, 31]  # original unchanged


def test_reorder_all_vics_for_dtd_immutability():
    """The function never mutates the input list in any case."""
    input_vics = [1, 3, 16, 31, 4]
    original = list(input_vics)

    reorder_all_vics_for_dtd(input_vics, 16)
    reorder_all_vics_for_dtd(input_vics, None)
    reorder_all_vics_for_dtd(input_vics, 1)

    assert input_vics == original, "Input list was mutated!"


# ---------------------------------------------------------------------------
# test_allocate_dtd_timings
# ---------------------------------------------------------------------------


def _make_dtd_timing(w, h, r):
    """Create a timing dict for testing allocate_dtd_timings."""
    return compute_timing(w, h, r)


def test_allocate_dtd_timings_hdmi():
    """HDMI: base_block_dtd excluded from CEA DTDs; all non-base go to extra.

    is_hdmi=True, base_block_dtd=t1, dtd_modes=[t1, t2, t3]
    → cea_dtd_timings = [t2, t3], extra = [t2, t3], base = [t1]
    """
    t1 = _make_dtd_timing(3440, 1440, 60)
    t2 = _make_dtd_timing(3440, 1440, 50)
    t3 = _make_dtd_timing(2560, 1080, 60)

    result = allocate_dtd_timings(
        is_hdmi=True,
        base_block_dtd=t1,
        dtd_modes=[t1, t2, t3],
        all_vics=[16, 1],
        needs_display_id=False,
    )

    assert result.base_block_timings == [t1]
    assert result.extra_timings == [t2, t3]
    assert result is not None
    # Verify frozen
    assert isinstance(result, DtdAllocation)
    assert isinstance(result.base_block_timings, list)
    assert isinstance(result.extra_timings, list)


def test_allocate_dtd_timings_dp_single_vic():
    """DP: base + 2 DTDs, all_vics=[1] → base gets 2nd, extra gets 3rd.

    is_hdmi=False, len(all_vics)=1, len(cea_dtd_timings)=2 >= 1, no display_id
    → base = [t1, t2], extra = [t3]
    """
    t1 = _make_dtd_timing(3440, 1440, 60)
    t2 = _make_dtd_timing(3440, 1440, 50)
    t3 = _make_dtd_timing(2560, 1080, 60)

    result = allocate_dtd_timings(
        is_hdmi=False,
        base_block_dtd=t1,
        dtd_modes=[t1, t2, t3],
        all_vics=[1],
        needs_display_id=False,
    )

    assert result.base_block_timings == [t1, t2]
    assert result.extra_timings == [t3]


def test_allocate_dtd_timings_dp_multi_vic():
    """DP: base + 2 DTDs, all_vics=[1, 16] → len(all_vics)>1 so base=[t1] only.

    is_hdmi=False, len(all_vics)=2 > 1
    → DP path: len(cea_dtd_timings) >= 1 AND len(all_vics) <= 1 → FALSE
    → base = [t1], extra = cea_dtd_timings[1:] = [t3]
    """
    t1 = _make_dtd_timing(3440, 1440, 60)
    t2 = _make_dtd_timing(3440, 1440, 50)
    t3 = _make_dtd_timing(2560, 1080, 60)

    result = allocate_dtd_timings(
        is_hdmi=False,
        base_block_dtd=t1,
        dtd_modes=[t1, t2, t3],
        all_vics=[1, 16],
        needs_display_id=False,
    )

    assert result.base_block_timings == [t1]
    assert result.extra_timings == [t3]


def test_allocate_dtd_timings_identity_filter():
    """Identity filter: equal-valued but different object is NOT excluded.

    base_block_dtd is a NEW dict with the same values as t1 but is not t1.
    cea_dtd_timings should include BOTH t1 and t2 (neither is base_block_dtd by identity).
    For HDMI, base_block_timings = [different_base] and extra_timings = [t1, t2].
    """
    t1 = _make_dtd_timing(3440, 1440, 60)
    t2 = _make_dtd_timing(3440, 1440, 50)

    # Create a dict that equals t1 in value but is a different object
    different_base = dict(t1)
    assert different_base is not t1  # definitely different object
    assert different_base == t1        # but same values

    result = allocate_dtd_timings(
        is_hdmi=True,
        base_block_dtd=different_base,
        dtd_modes=[t1, t2],
        all_vics=[1],
        needs_display_id=False,
    )

    # Both t1 and t2 should be in extra (neither matches different_base by identity)
    assert t1 in result.extra_timings
    assert t2 in result.extra_timings
    # base_block_timings = [different_base] (HDMI always includes base_block_dtd if not None)
    assert result.base_block_timings == [different_base]


def test_allocate_dtd_timings_dp_no_extra_dtds():
    """DP with only base_block_dtd in dtd_modes → no extra, base=[t1]."""
    t1 = _make_dtd_timing(3440, 1440, 60)

    result = allocate_dtd_timings(
        is_hdmi=False,
        base_block_dtd=t1,
        dtd_modes=[t1],
        all_vics=[1],
        needs_display_id=False,
    )

    assert result.base_block_timings == [t1]
    assert result.extra_timings == []


def test_allocate_dtd_timings_hdmi_none_base():
    """HDMI with None base_block_dtd (impossible-preferred): base=[]."""
    result = allocate_dtd_timings(
        is_hdmi=True,
        base_block_dtd=None,
        dtd_modes=[],
        all_vics=[16, 1],
        needs_display_id=False,
    )

    assert result.base_block_timings == []
    assert result.extra_timings == []


def test_allocate_dtd_timings_dp_needs_display_id():
    """DP with needs_display_id=True → base block gets only base_block_dtd."""
    t1 = _make_dtd_timing(3440, 1440, 60)
    t2 = _make_dtd_timing(3440, 1440, 50)

    result = allocate_dtd_timings(
        is_hdmi=False,
        base_block_dtd=t1,
        dtd_modes=[t1, t2],
        all_vics=[1],
        needs_display_id=True,
    )

    # needs_display_id=True → condition fails, base gets only base
    assert result.base_block_timings == [t1]
    assert result.extra_timings == []


# ---------------------------------------------------------------------------
# test_plan_extensions
# ---------------------------------------------------------------------------


def _make_state(iface="DisplayPort", color_depth=8, audio=None):
    """Build a minimal state dict for plan_extensions."""
    return {
        "iface": iface,
        "colorDepth": color_depth,
        "audio": audio,
        "displayName": "Test Monitor",
        "mfgId": "AAA",
        "dpi": 110,
        "hdr": None,
    }


def test_plan_extensions_dp_single_dtd_only():
    """DP single DTD-only (3440x1440@60): no VICs, 0 extensions.

    all_vics = (1,), dtd_modes = [t1], no extra DTDs.
    needs_cea_extension = False → all counts 0.
    """
    timings = _dp_timings((3440, 1440, 60))
    state = _make_state()

    plan = plan_extensions(state, timings)

    assert plan.cea_extension_count == 0
    assert plan.display_id_block_count == 0
    assert plan.needs_block_map is False
    assert plan.total_extensions == 0
    assert plan.needs_cea_extension is False


def test_plan_extensions_dp_two_dtds():
    """DP two DTDs (3440x1440@60 + 3440x1440@50): both fit in base block.

    all_vics = (1,), dtd_modes = [t60, t50]
    → cea_dtd_timings = [t50], len=1 (not >1) → extra = []
    → base = [t60, t50] (DP path: len(cea_dtd) >= 1 AND len(all_vics) <= 1)
    → needs_cea_extension = False (no extra, no multi-VIC, not HDMI)
    """
    timings = _dp_timings((3440, 1440, 60), (3440, 1440, 50))
    state = _make_state()

    plan = plan_extensions(state, timings)

    assert plan.cea_extension_count == 0
    assert plan.display_id_block_count == 0
    assert plan.needs_block_map is False
    assert plan.total_extensions == 0
    assert plan.needs_cea_extension is False


@pytest.mark.skipif(
    True,
    reason="HDMI 1080p60 has multiple VICs → needs_cea_extension=True → "
    "requires compute_data_block_size (Task 10). Skipping until T10.",
)
def test_plan_extensions_hdmi_1080p60():
    """HDMI 1080p60: 1 CEA extension (VSDB), 0 DisplayID, no block map.

    Skipped until Task 10 because HDMI always needs_cea_extension=True,
    which triggers compute_first_block_dtd_capacity.
    """
    pytest.importorskip("edid_generator.encoding.cea_extension")
    timings = _dp_timings((1920, 1080, 60))
    state = _make_state(iface="HDMI")

    plan = plan_extensions(state, timings)

    assert plan.needs_cea_extension is True
    assert plan.cea_extension_count == 1
    assert plan.display_id_block_count == 0
    assert plan.needs_block_map is False
    assert plan.total_extensions == 1


@pytest.mark.skipif(
    True,
    reason="HDMI with DisplayID needs_cea_extension=True + data_extensions >= 2 "
    "→ requires compute_data_block_size (Task 10). Skipping until T10.",
)
def test_plan_extensions_hdmi_block_map():
    """HDMI with DisplayID → block map needed when data_extensions >= 2.

    Skipped until Task 10 because it requires compute_data_block_size.
    """
    pytest.importorskip("edid_generator.encoding.cea_extension")
    # 3440x1440@60 (DTD) + a DisplayID-level resolution
    # A resolution > 655350 kHz goes to display_id_modes
    large_timing = compute_timing(6400, 4800, 60)
    assert large_timing["pixelClockKhz"] > 655350
    timings = [
        compute_timing(3440, 1440, 60),  # DTD
        large_timing,                     # DisplayID
    ]
    state = _make_state(iface="HDMI")

    plan = plan_extensions(state, timings)

    assert plan.needs_cea_extension is True
    assert plan.display_id_block_count > 0
    assert plan.needs_block_map is True


def test_plan_extensions_dp_raises_on_missing_fallback():
    """When preferred exceeds DTD limit and no fallback exists, raise."""
    # Use a resolution that has no VIC and would exceed DTD limit
    # 6400x4800@60 has clock > 655350, and fallback tries rates [60,50,48,30,24]
    # If no rate fits DTD, fallback_dtd = None
    # Let's use compute_timing to find such a resolution
    large = compute_timing(6400, 4800, 60)
    assert large["pixelClockKhz"] > 655350, "Expected clock > DTD limit"
    timings = [large]
    state = _make_state()

    with pytest.raises(Exception, match="Cannot generate EDID"):
        plan_extensions(state, timings)
