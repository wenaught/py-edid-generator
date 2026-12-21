"""Mode classification and preferred fallback (the `mode-selection` core).

Classifies timing modes into VIC / DTD / DisplayID groups and computes
preferred-mode fallback logic.
"""

from __future__ import annotations

from dataclasses import dataclass

from .constants import FRL_LEVELS, MAX_DTD_CLOCK_KHZ, VIC_TABLE, find_matching_vics
from .timing import compute_timing

# ---------------------------------------------------------------------------
# Classification — frozen dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Classification:
    """Immutable classification of timing modes.

    All fields are immutable after construction — the frozen dataclass
    guarantees top-level immutability.  Nested structures: ``all_vics`` is
    a ``tuple`` (fully immutable).  ``vic_modes`` entries store ``"vics"``
    as ``tuple`` (not ``list``) so the VIC list cannot be mutated in place.
    The timing dict references are left as-is to preserve ``is``-identity
    semantics that the planner relies on.

    :param vic_modes: List of VIC-mode timing dicts.
    :param dtd_modes: List of DTD-mode timing dicts.
    :param display_id_modes: List of DisplayID-mode timing dicts.
    :param all_vics: Ordered tuple of all VIC numbers.
    :param preferred_vic: Preferred VIC number, or ``None``.
    :param max_vic_clock_khz: Maximum VIC clock in kHz.
    :param needs_frl: Whether FRL is required.
    :param frl_level: FRL level number.
    :param needs_display_id: Whether any DisplayID modes were classified.
    :param fallback_dtd: Fallback DTD timing dict, or ``None``.
    """

    vic_modes: list
    dtd_modes: list
    display_id_modes: list
    all_vics: tuple[int, ...]
    preferred_vic: int | None
    max_vic_clock_khz: int
    needs_frl: bool
    frl_level: int
    needs_display_id: bool
    fallback_dtd: dict | None


# ---------------------------------------------------------------------------
# classify_modes
# ---------------------------------------------------------------------------

def classify_modes(all_timings: list, color_depth: int) -> Classification:
    """Classify *all_timings* into VIC / DTD / DisplayID groups.

    :param all_timings:
        List of timing dicts produced by :func:`compute_timing`.
    :param color_depth:
        Bits-per-channel (6/8/10/12); defaults to 8 when falsy.
    :returns: Frozen dataclass describing the classification.
    :rtype: Classification
    """
    vic_modes: list = []
    dtd_modes: list = []
    display_id_modes: list = []
    all_vics_set: set[int] = {1}  # VIC 1 always auto-included

    # Phase 1: classify each timing
    for timing in all_timings:
        vics = find_matching_vics(timing["hActive"], timing["vActive"], timing["refreshRate"])
        if vics:
            vic_modes.append({"timing": timing, "vics": tuple(vics)})
            for v in vics:
                all_vics_set.add(v)
        elif timing["pixelClockKhz"] <= MAX_DTD_CLOCK_KHZ:
            dtd_modes.append(timing)
        else:
            display_id_modes.append(timing)

    # Phase 2: preferred VIC
    # Only if vic_modes is non-empty AND the first vic_mode's timing IS the
    # very first timing object (identity check).
    preferred_vic: int | None = None
    if vic_modes and vic_modes[0]["timing"] is all_timings[0]:
        preferred_vic = vic_modes[0]["vics"][0]

    # Phase 3: lead VIC — preferredVic, else first non-1 VIC from vicModes
    lead_vic: int | None = preferred_vic
    if not lead_vic:
        for vm in vic_modes:
            non_one = next((v for v in vm["vics"] if v != 1), None)
            if non_one is not None:
                lead_vic = non_one
                break

    # Phase 4: all_vics ordering — [lead, *sorted(rest)] or just sorted
    if lead_vic:
        all_vics = (lead_vic,) + tuple(
            sorted(v for v in all_vics_set if v != lead_vic)
        )
    else:
        all_vics = tuple(sorted(all_vics_set))

    # Phase 5: max VIC clock from VIC_TABLE
    max_vic_clock_khz = 0
    for vic in all_vics:
        info = VIC_TABLE.get(vic)
        if info and info["clockKhz"] > max_vic_clock_khz:
            max_vic_clock_khz = info["clockKhz"]

    # Phase 6: FRL computation
    max_cvt_clock_khz = max((t["pixelClockKhz"] for t in all_timings), default=0)
    max_clock_khz = max(max_cvt_clock_khz, max_vic_clock_khz)
    max_pixel_clock_mhz = max_clock_khz / 1000
    bpc = color_depth or 8
    required_gbps = max_pixel_clock_mhz * bpc * 3 / 1000
    tmds_bandwidth_mhz = max_pixel_clock_mhz * (bpc / 8)
    needs_frl = tmds_bandwidth_mhz > 600

    frl_level = 0
    if needs_frl:
        for fl in FRL_LEVELS:
            if fl["bandwidthGbps"] >= required_gbps:
                frl_level = fl["level"]
                break
        # If no level is sufficient, cap at level 6
        if frl_level == 0 and required_gbps > 0:
            frl_level = 6

    # Phase 7: needs_display_id
    needs_display_id = len(display_id_modes) > 0

    # Phase 8: fallback_dtd — only when preferred timing exceeds DTD limit
    fallback_dtd: dict | None = None
    preferred = all_timings[0] if all_timings else None
    if preferred and preferred["pixelClockKhz"] > MAX_DTD_CLOCK_KHZ:
        fallback_rates = [60, 50, 48, 30, 24]
        for rate in fallback_rates:
            fb = compute_timing(preferred["hActive"], preferred["vActive"], rate)
            if fb["pixelClockKhz"] <= MAX_DTD_CLOCK_KHZ:
                fb["width"] = preferred["hActive"]
                fb["height"] = preferred["vActive"]
                fallback_dtd = fb
                break

    return Classification(
        vic_modes=vic_modes,
        dtd_modes=dtd_modes,
        display_id_modes=display_id_modes,
        all_vics=all_vics,
        preferred_vic=preferred_vic,
        max_vic_clock_khz=max_vic_clock_khz,
        needs_frl=needs_frl,
        frl_level=frl_level,
        needs_display_id=needs_display_id,
        fallback_dtd=fallback_dtd,
    )


# ---------------------------------------------------------------------------
# find_preferred_fallback
# ---------------------------------------------------------------------------

def find_preferred_fallback(width: int, height: int) -> dict | None:
    """Find a CVT-RB timing for *width*×*height* that fits within the DTD limit.

    Tries rates ``[60, 50, 48, 30, 24]`` in order and returns the first
    timing with ``pixelClockKhz <= 655350``, enriched with ``width``/
    ``height`` keys.  Returns ``None`` when no rate fits.

    :param width: Horizontal active pixels.
    :param height: Vertical active lines.
    :returns: Timing dict with ``width``/``height`` keys, or ``None``.
    :rtype: dict or None
    """
    for rate in (60, 50, 48, 30, 24):
        t = compute_timing(width, height, rate)
        if t["pixelClockKhz"] <= MAX_DTD_CLOCK_KHZ:
            t["width"] = width
            t["height"] = height
            return t
    return None
