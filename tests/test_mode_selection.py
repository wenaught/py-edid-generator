"""Tests for ``mode_selection`` — selection session, VIC tracking, preferred feedback.

Port of JS ``generate-edid.mjs`` L184–476 (selection session core), minus all
``p.*`` (prompt/UI) calls.  Tests verify:

  * resolution/rate option shapes and hints
  * VIC tracking on ``add_mode``
  * SVD overflow detection and exact rollback
  * preferred mode validation (fallback, impossible rejection)
  * default preferred index computation
  * ``ordered_timings`` ordering (preferred first)
  * ``encoding_summary`` line shapes
  * ``default_filename`` format
"""

import pytest

from edid_generator.constants import MAX_SVD_VICS, find_matching_vics
from edid_generator.classification import Classification, classify_modes
from edid_generator.mode_selection import (
    AddModeResult,
    ModeSelectionSession,
    PrefResult,
)
from edid_generator.timing import compute_timing


# ---------------------------------------------------------------------------
# Resolution & rate options
# ---------------------------------------------------------------------------


class TestResolutionOptions:
    def test_initial_empty(self):
        s = ModeSelectionSession()
        opts = s.resolution_options()
        # Must include all VIC resolutions + "custom" entry
        assert any(o["value"] == "custom" for o in opts)
        # Each preset must have value, label, hint keys
        for o in opts:
            assert "value" in o
            assert "label" in o
            assert "hint" in o

    def test_already_selected_label(self):
        s = ModeSelectionSession()
        s.selected_modes.append(
            {"width": 1920, "height": 1080, "rates": []}
        )
        opts = s.resolution_options()
        already = [
            o for o in opts if o["value"] == "1920x1080"
        ]
        assert len(already) == 1
        assert "[already added]" in already[0]["label"]
        assert already[0]["hint"] == "skip"

    def test_done_option(self):
        s = ModeSelectionSession()
        # No done when no modes selected
        assert not any(o["value"] == "done" for o in s.resolution_options())
        s.selected_modes.append({"width": 1920, "height": 1080, "rates": []})
        opts = s.resolution_options()
        assert any(o["value"] == "done" for o in opts)


class TestRateOptions:
    def test_vic_resolution_has_vic_hints(self):
        """For a VIC-supported resolution, each option includes VIC hints."""
        s = ModeSelectionSession()
        opts, defaults = s.rate_options(1920, 1080)
        # 1920x1080 has VICs
        vic_opts = [o for o in opts if o["hint"] is not None]
        assert len(vic_opts) > 0
        assert any("VIC" in o["hint"] for o in vic_opts)
        assert defaults == [60]

    def test_non_vic_resolution_no_vic_hints(self):
        """Non-VIC resolution should not have VIC hints."""
        s = ModeSelectionSession()
        opts, defaults = s.rate_options(2560, 1440)
        for o in opts:
            if o.get("hint"):
                assert "VIC" not in o["hint"]
        assert defaults == [60]

    def test_custom_entries_present(self):
        s = ModeSelectionSession()
        opts, _ = s.rate_options(1920, 1080)
        values = [o["value"] for o in opts]
        assert "custom" in values

    def test_default_rates_non_vic_resolution(self):
        """For non-VIC resolutions, default is [60]."""
        s = ModeSelectionSession()
        _, defaults = s.rate_options(1024, 768)
        assert defaults == [60]


# ---------------------------------------------------------------------------
# VIC tracking on add_mode
# ---------------------------------------------------------------------------


class TestAddModeVICTracking:
    def test_session_tracks_vics(self):
        s = ModeSelectionSession()
        r = s.add_mode(1920, 1080, [60])
        assert r.ok
        assert 16 in s.added_vic_set
        assert len(s.all_timings) == 1

    def test_multi_rate_adds_all_timings(self):
        s = ModeSelectionSession()
        r = s.add_mode(1920, 1080, [60, 120])
        assert r.ok
        assert len(s.all_timings) == 2
        assert len(s.selected_modes) == 1
        assert len(s.selected_modes[0]["rates"]) == 2

    def test_new_vics_returned(self):
        s = ModeSelectionSession()
        r = s.add_mode(1920, 1080, [60])
        assert r.ok
        assert 16 in r.new_vics

    def test_vic_not_duplicated_in_set(self):
        """Adding same resolution+rate again should NOT re-add VIC 16."""
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        before = len(s.added_vic_set)
        s.add_mode(1920, 1080, [60])
        assert len(s.added_vic_set) == before  # VIC 16 already present


# ---------------------------------------------------------------------------
# SVD overflow rollback
# ---------------------------------------------------------------------------


class TestSVDOFlowRollback:
    def test_svd_overflow_rolls_back(self):
        """Seed 31 VICs (excluding VIC 16) → add VIC 16 → 32 > 31 → overflow.

        After rollback: added_vic_set reverts to 31 items, all_timings
        unchanged, selected_modes unchanged.
        """
        s = ModeSelectionSession()
        # 31 VICs excluding VIC 16
        seed_vics = set(range(2, 16)) | set(range(17, 34))  # 14 + 17 = 31
        s.added_vic_set = seed_vics
        s.current_vic_count = 31

        before_timings = list(s.all_timings)
        before_selected = list(s.selected_modes)

        r = s.add_mode(1920, 1080, [60])

        assert not r.ok
        assert "SVD overflow" in r.reason
        # State reverts to pre-add
        assert s.added_vic_set == seed_vics
        assert s.current_vic_count == 31
        assert len(s.all_timings) == len(before_timings)
        assert s.selected_modes == before_selected

    def test_svd_overflow_reason_matches_js(self):
        """Reason string uses the post-add VIC count (JS L340)."""
        s = ModeSelectionSession()
        # 31 VICs excluding VIC 16
        s.added_vic_set = set(range(2, 16)) | set(range(17, 34))
        s.current_vic_count = 31

        r = s.add_mode(1920, 1080, [60])
        # After adding VIC 16 → 32 VICs; reason uses 32
        assert r.reason == "SVD overflow: 32/31 VICs. Cannot add this mode. Remove some rates or use custom (non-VIC) rates."

    def test_timings_removed_on_rollback(self):
        """all_timings must NOT contain the timing dicts from the rolled-back add."""
        s = ModeSelectionSession()
        s.added_vic_set = set(range(2, 16)) | set(range(17, 34))
        s.current_vic_count = 31

        s.add_mode(1920, 1080, [60])
        # No new timing should have been added
        assert len(s.all_timings) == 0

    def test_timing_dict_mutated_even_on_rollback(self):
        """JS mutates timing dict BEFORE rollback; returned timings still have width/height."""
        s = ModeSelectionSession()
        s.added_vic_set = set(range(2, 16)) | set(range(17, 34))
        s.current_vic_count = 31

        r = s.add_mode(1920, 1080, [60])
        # The returned mode timings should have width/height (JS mutates before rollback)
        assert r.timings[0]["timing"]["width"] == 1920
        assert r.timings[0]["timing"]["height"] == 1080

    def test_success_case_adds_mode(self):
        """Normal add_mode when under the VIC limit."""
        s = ModeSelectionSession()
        # 30 VICs (under limit), ensure VIC 16 is available
        s.added_vic_set = set(range(2, 16)) | set(range(17, 33))  # 30 VICs
        s.current_vic_count = 30

        r = s.add_mode(1920, 1080, [60])
        assert r.ok
        assert len(s.selected_modes) == 1
        assert 16 in s.added_vic_set  # Now 31
        assert s.current_vic_count == 31  # Session count synced after success


# ---------------------------------------------------------------------------
# Preferred mode selection & fallback
# ---------------------------------------------------------------------------


class TestPreferredSelection:
    def test_preferred_fallback_reported(self):
        """4096x2160@120 has clock > 655 MHz but has a valid DTD fallback."""
        s = ModeSelectionSession()
        s.add_mode(4096, 2160, [120])
        res = s.choose_preferred(0)
        assert res.ok
        assert res.fallback is not None
        assert res.fallback["pixelClockKhz"] <= 655350

    def test_preferred_impossible_rejected(self):
        """Inject two extreme custom modes with no possible fallback (multi-timing path)."""
        s = ModeSelectionSession()
        # 15360x8640 has no DTD fallback (all clocks > 655 MHz)
        timing1 = compute_timing(15360, 8640, 60)
        timing1["width"] = 15360
        timing1["height"] = 8640
        s.all_timings.append(timing1)
        # Add a second timing to ensure multi-timing validation path
        timing2 = compute_timing(15360, 8640, 30)
        timing2["width"] = 15360
        timing2["height"] = 8640
        s.all_timings.append(timing2)
        res = s.choose_preferred(0)
        assert not res.ok
        assert "no fallback DTD possible" in res.reason

    def test_single_timing_low_clock_ok(self):
        """Single timing with clock <= 655 MHz → ok, no fallback."""
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        res = s.choose_preferred(0)
        assert res.ok
        assert res.fallback is None

    def test_single_timing_high_clock_no_fallback(self):
        """Single timing with clock > 655 MHz and no fallback."""
        s = ModeSelectionSession()
        timing = compute_timing(15360, 8640, 60)
        timing["width"] = 15360
        timing["height"] = 8640
        s.all_timings.append(timing)
        res = s.choose_preferred(0)
        assert not res.ok
        assert res.reason == (
            "15360x8640 cannot have a preferred DTD "
            "(clock > 655 MHz). EDID will use builder fallback."
        )


class TestDefaultPreferredIndex:
    def test_sorts_by_pixel_count_desc_then_rate_desc(self):
        s = ModeSelectionSession()
        # Add lower-resolution first (should NOT be default preferred)
        s.add_mode(1920, 1080, [60])
        # Add higher-resolution second (should be default preferred)
        s.add_mode(3840, 2160, [30])
        idx = s.default_preferred_index()
        # 3840x2160 > 1920x1080 in pixel count
        assert s.all_timings[idx]["hActive"] == 3840

    def test_excluded_indices_skipped(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        s.add_mode(3840, 2160, [60])
        # Exclude index 1 (higher-res); should default to 0
        idx = s.default_preferred_index(excluded_indices={1})
        assert idx == 0


# ---------------------------------------------------------------------------
# ordered_timings
# ---------------------------------------------------------------------------


class TestOrderedTimings:
    def test_preferred_first(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        s.add_mode(3840, 2160, [60])
        t = s.ordered_timings(0)
        assert t[0] is s.all_timings[0]
        assert len(t) == len(s.all_timings)

    def test_preferred_second(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        s.add_mode(3840, 2160, [60])
        t = s.ordered_timings(1)
        assert t[0] is s.all_timings[1]
        assert t[1] is s.all_timings[0]

    def test_no_duplicates(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        t = s.ordered_timings(0)
        assert len(t) == len(s.all_timings)
        assert t[0] is s.all_timings[0]


# ---------------------------------------------------------------------------
# summary_lines
# ---------------------------------------------------------------------------


class TestSummaryLines:
    def test_single_mode(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        lines = s.summary_lines()
        assert lines == ["  1920x1080 @ 60Hz"]

    def test_multi_rate(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60, 120])
        lines = s.summary_lines()
        assert lines == ["  1920x1080 @ 60Hz, 120Hz"]

    def test_multi_resolution(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        s.add_mode(3840, 2160, [60])
        lines = s.summary_lines()
        assert len(lines) == 2

    def test_empty(self):
        s = ModeSelectionSession()
        assert s.summary_lines() == []


# ---------------------------------------------------------------------------
# encoding_summary
# ---------------------------------------------------------------------------


class TestEncodingSummary:
    def test_svd_count_line(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        cls = classify_modes(s.all_timings, 8)
        lines = s.encoding_summary(cls, len(s.added_vic_set))
        assert lines[0] == "  SVD count: 2/31"

    def test_vic_line_present(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        cls = classify_modes(s.all_timings, 8)
        lines = s.encoding_summary(cls, len(s.added_vic_set))
        assert any("→ VIC 16 (SVD)" in l for l in lines)

    def test_dtd_line_present(self):
        """A custom non-VIC mode (e.g. 2560x1440) should appear as DTD."""
        s = ModeSelectionSession()
        s.add_mode(2560, 1440, [60])
        cls = classify_modes(s.all_timings, 8)
        lines = s.encoding_summary(cls, len(s.added_vic_set))
        assert any("→ DTD" in l for l in lines)

    def test_frl_line_present(self):
        """5120x2160@120 needs FRL (clock > 600 MHz TMDS equivalent)."""
        s = ModeSelectionSession()
        s.add_mode(5120, 2160, [120])
        cls = classify_modes(s.all_timings, 8)
        lines = s.encoding_summary(cls, len(s.added_vic_set))
        assert any("FRL" in l for l in lines)

    def test_displayid_line_present(self):
        """A custom non-VIC high-clock mode (e.g. 15360x8640@60) is DisplayID."""
        s = ModeSelectionSession()
        timing = compute_timing(15360, 8640, 60)
        timing["width"] = 15360
        timing["height"] = 8640
        s.all_timings.append(timing)
        cls = classify_modes(s.all_timings, 8)
        lines = s.encoding_summary(cls, len(s.added_vic_set))
        assert any("DisplayID" in l for l in lines)

    def test_fallback_dtd_line(self):
        """Preferred timing with clock > 655 MHz should show fallback DTD."""
        s = ModeSelectionSession()
        s.add_mode(4096, 2160, [120])
        cls = classify_modes(s.all_timings, 8)
        lines = s.encoding_summary(cls, len(s.added_vic_set))
        assert any("fallback" in l.lower() for l in lines)


# ---------------------------------------------------------------------------
# default_filename
# ---------------------------------------------------------------------------


class TestDefaultFilename:
    def test_format(self):
        s = ModeSelectionSession()
        filename = s.default_filename({"hActive": 1920, "vActive": 1080})
        assert filename == "1920x1080.bin"

    def test_4k(self):
        s = ModeSelectionSession()
        filename = s.default_filename({"hActive": 3840, "vActive": 2160})
        assert filename == "3840x2160.bin"


# ---------------------------------------------------------------------------
# PrefResult and AddModeResult shapes
# ---------------------------------------------------------------------------


class TestResultShapes:
    def test_add_mode_result_fields(self):
        s = ModeSelectionSession()
        r = s.add_mode(1920, 1080, [60])
        assert r.ok is True
        assert r.reason is None
        assert isinstance(r.timings, list)
        assert isinstance(r.new_vics, list)

    def test_pref_result_fields(self):
        s = ModeSelectionSession()
        s.add_mode(1920, 1080, [60])
        res = s.choose_preferred(0)
        assert hasattr(res, "ok")
        assert hasattr(res, "reason")
        assert hasattr(res, "fallback")
        assert hasattr(res, "preferred_timing")
