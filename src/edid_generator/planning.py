"""Extension planner — block counts, DTD allocation, VIC ordering.

Port of ``buildEdidBinary`` (lib/edid-builder.mjs L256–384) planning logic:
compute_max_tmds_mhz, compute_first_block_dtd_capacity, allocate_dtd_timings,
reorder_all_vics_for_dtd, plan_extensions.

Candidate 5 dead-branch collapse: the JS L340–344 has two identical branches
that both assign ``ceaDtdTimings.length > 1 ? ceaDtdTimings.slice(1) : []``.
The Python implementation collapses these into a single expression.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .classification import Classification, classify_modes
from .constants import MAX_DTD_CLOCK_KHZ, VIC_STANDARD_TIMINGS, find_matching_vics


# ---------------------------------------------------------------------------
# Frozen dataclasses — return types
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DtdAllocation:
    """DTD timing allocation between the base EDID block and CEA extensions."""

    base_block_timings: list[dict]
    extra_timings: list[dict]


@dataclass(frozen=True)
class ExtensionPlan:
    """Extension-block count plan for an EDID binary.

    ``cea_extension_count`` and ``display_id_block_count`` are data blocks.
    ``needs_block_map`` is a separate block when HDMI + 2+ data blocks.
    ``total_extensions`` includes the block-map if applicable.
    ``needs_cea_extension`` mirrors the JS ``needsCeaExtension`` guard.
    """

    cea_extension_count: int
    display_id_block_count: int
    needs_block_map: bool
    total_extensions: int
    needs_cea_extension: bool


# ---------------------------------------------------------------------------
# compute_max_tmds_mhz  — JS L256–262
# ---------------------------------------------------------------------------


def compute_max_tmds_mhz(
    all_timings: list[dict],
    color_depth: int,
    classification: Classification,
) -> float:
    """Maximum TMDS clock in MHz across all timings at a given color depth.

    Considers both CVT-computed pixel clocks and VIC standard clocks.

    Parameters
    ----------
    all_timings:
        List of timing dicts (at least one in practice).
    color_depth:
        Bits-per-channel (6/8/10/12).
    classification:
        Classification object (may be ``None`` — handled in callers).

    Returns
    -------
    float
        Maximum TMDS bandwidth in MHz.
    """
    max_cvt_clock_khz = max(
        (t["pixelClockKhz"] for t in all_timings),
        default=0,
    )
    max_vic_clock_khz = classification.max_vic_clock_khz if classification else 0
    max_pixel_clock_khz = max(max_cvt_clock_khz, max_vic_clock_khz)
    max_clock_mhz = (math.ceil(max_pixel_clock_khz / 10000) + 1) * 10
    return max_clock_mhz * (color_depth / 8)


# ---------------------------------------------------------------------------
# _first_block_dtd_capacity_from_data_block_size  — helper for T8 tests
# ---------------------------------------------------------------------------


def _first_block_dtd_capacity_from_data_block_size(
    data_block_size: int,
) -> int:
    """Pure arithmetic: ``(127 - (4 + data_block_size)) // 18``.

    This is the inner computation of
    ``compute_first_block_dtd_capacity``.  Tests can call this directly
    without importing ``compute_data_block_size`` (which lands at Task 10).

    Parameters
    ----------
    data_block_size:
        Size of the CEA data block in bytes.

    Returns
    -------
    int
        Number of 18-byte DTDs that fit in the first CEA extension block.
    """
    return (127 - (4 + data_block_size)) // 18


# ---------------------------------------------------------------------------
# compute_first_block_dtd_capacity  — JS L267–270
# ---------------------------------------------------------------------------


def compute_first_block_dtd_capacity(
    state: dict,
    hdmi_params: dict | None,
    classification: Classification,
) -> int:
    """Compute how many DTDs fit in the first CEA extension block.

    This calls ``compute_data_block_size`` which is defined in
    ``edid_generator.encoding.cea_extension`` (Task 10).  For T8,
    the function raises a clear ``ImportError`` when the module is not
    yet available — HDMI tests skip themselves with
    ``pytest.importorskip``.

    Parameters
    ----------
    state:
        Generator state dict (``iface``, ``audio``, etc.).
    hdmi_params:
        ``None`` for DP; ``{"maxTmdsMhz": ..., "audioConfig": ...}`` for HDMI.
    classification:
        Classification of the timing modes.

    Returns
    -------
    int
        Number of 18-byte DTDs that fit in the first CEA extension block.

    Raises
    ------
    ImportError
        When ``compute_data_block_size`` is not yet available (pre-Task 10).
    """
    try:
        from edid_generator.encoding.cea_extension import (
            compute_data_block_size,
        )
    except ImportError:
        raise ImportError(
            "compute_data_block_size lands in Task 10 "
            "(edid_generator.encoding.cea_extension module not yet available)"
        ) from None

    data_block_size = compute_data_block_size(state, hdmi_params, classification)
    return _first_block_dtd_capacity_from_data_block_size(data_block_size)


# ---------------------------------------------------------------------------
# reorder_all_vics_for_dtd  — JS L306–311 (immutable)
# ---------------------------------------------------------------------------


def reorder_all_vics_for_dtd(
    all_vics: list[int],
    dtd_matching_vic: int | None,
) -> list[int]:
    """Return a new list with *dtd_matching_vic* leading.

    Never mutates the input list.  Returns a copy unchanged when
    ``dtd_matching_vic`` is ``None`` or already first.

    Parameters
    ----------
    all_vics:
        Ordered list of VIC numbers.
    dtd_matching_vic:
        VIC that matches the first DTD resolution/rate, or ``None``.

    Returns
    -------
    list[int]
        Reordered list (``dtd_matching_vic`` first, then remaining VICs
        in their original order, excluding the moved VIC).
    """
    if dtd_matching_vic is None or (all_vics and all_vics[0] == dtd_matching_vic):
        return list(all_vics)
    return [dtd_matching_vic] + [v for v in all_vics if v != dtd_matching_vic]


# ---------------------------------------------------------------------------
# allocate_dtd_timings  — JS L326–358 (Candidate 5 dead-branch collapse)
# ---------------------------------------------------------------------------


def allocate_dtd_timings(
    is_hdmi: bool,
    base_block_dtd: dict | None,
    dtd_modes: list[dict],
    all_vics: list[int],
    needs_display_id: bool,
) -> DtdAllocation:
    """Allocate DTD timings between base block and CEA extensions.

    Implements the JS L326–358 allocation rules with Candidate 5's
    dead-branch collapse (the duplicated ``if/else`` at L340–344).

    Parameters
    ----------
    is_hdmi:
        ``True`` when the interface is HDMI.
    base_block_dtd:
        The timing dict for the base block (may be ``None`` for
        impossible-preferred cases; caller is expected to raise).
    dtd_modes:
        List of DTD-mode timing dicts (not VIC modes, not DisplayID).
    all_vics:
        Reordered list of VIC numbers (pre-reordered by the caller).
    needs_display_id:
        Whether any DisplayID modes were classified.

    Returns
    -------
    DtdAllocation
        Frozen dataclass with ``base_block_timings`` and ``extra_timings``.
    """
    # Identity filter: remove base_block_dtd from dtd_modes
    cea_dtd_timings = [t for t in dtd_modes if t is not base_block_dtd]

    # Extra timings
    if is_hdmi:
        extra_timings = cea_dtd_timings
    else:
        # Candidate 5 dead-branch collapse: both JS branches are identical
        extra_timings = (
            cea_dtd_timings[1:] if len(cea_dtd_timings) > 1 else []
        )

    # Base block timings
    if is_hdmi:
        base_block_timings = (
            [base_block_dtd] if base_block_dtd is not None else []
        )
    else:
        if (
            len(cea_dtd_timings) >= 1
            and len(all_vics) <= 1
            and not needs_display_id
        ):
            base_block_block_dtd = [base_block_dtd] if base_block_dtd is not None else []
            base_block_timings = base_block_block_dtd + cea_dtd_timings[:1]
            extra_timings = cea_dtd_timings[1:]
        else:
            base_block_timings = (
                [base_block_dtd] if base_block_dtd is not None else []
            )

    return DtdAllocation(
        base_block_timings=base_block_timings,
        extra_timings=extra_timings,
    )


# ---------------------------------------------------------------------------
# plan_extensions  — JS L278–384 (first half: planning logic)
# ---------------------------------------------------------------------------


def plan_extensions(state: dict, all_timings: list[dict]) -> ExtensionPlan:
    """Plan extension blocks for an EDID binary.

    This is the first half of ``buildEdidBinary`` (JS L278–384): it
    classifies modes, determines the base block DTD, performs VIC
    matching and reordering, allocates DTD timings, and computes
    block counts — returning the ``ExtensionPlan``.

    The T9 builder calls this function AND independently computes
    base-block/extra timings via ``allocate_dtd_timings``.

    Parameters
    ----------
    state:
        Generator state dict with keys: ``iface``, ``colorDepth``,
        ``audio``, ``displayName``, ``mfgId``, ``dpi``, ``hdr``.
    all_timings:
        List of timing dicts (preferred first).

    Returns
    -------
    ExtensionPlan
        Frozen dataclass with block-count plan.

    Raises
    ------
    Exception
        If no base block DTD could be determined (preferred exceeds DTD
        limit and no fallback).
    """
    is_hdmi = state["iface"] == "HDMI"
    color_depth = state.get("colorDepth", 8)

    # Step 1: Classify modes
    classification = classify_modes(all_timings, color_depth)
    dtd_modes = classification.dtd_modes
    display_id_modes = classification.display_id_modes
    needs_display_id = classification.needs_display_id

    # Step 2: Determine base_block_dtd
    preferred = all_timings[0]
    preferred_fits = preferred["pixelClockKhz"] <= MAX_DTD_CLOCK_KHZ
    base_block_dtd = preferred if preferred_fits else classification.fallback_dtd

    # Step 3: VIC match — look up standard timing for base block DTD
    dtd_matching_vic: int | None = None
    if base_block_dtd:
        dtd_vics = find_matching_vics(
            base_block_dtd["hActive"],
            base_block_dtd["vActive"],
            base_block_dtd["refreshRate"],
        )
        for v in dtd_vics:
            vic_timing = VIC_STANDARD_TIMINGS.get(v)
            if vic_timing and vic_timing["pixelClockKhz"] <= MAX_DTD_CLOCK_KHZ:
                base_block_dtd = vic_timing
                dtd_matching_vic = v
                break

    # Step 4: Raise if no base block DTD
    if not base_block_dtd:
        preferred = all_timings[0]
        raise Exception(
            f"Cannot generate EDID: preferred timing "
            f"{preferred['hActive']}x{preferred['vActive']}@{preferred['refreshRate']}Hz "
            f"exceeds DTD limit and no fallback could be computed"
        )

    # Step 5: Build hdmi_params for HDMI
    hdmi_params = None
    if is_hdmi:
        hdmi_params = {
            "maxTmdsMhz": compute_max_tmds_mhz(
                all_timings, color_depth, classification
            ),
            "audioConfig": state.get("audio") or None,
        }

    # Step 6: Reorder VICs, allocate timings
    reordered_vics = reorder_all_vics_for_dtd(
        list(classification.all_vics), dtd_matching_vic
    )
    allocation = allocate_dtd_timings(
        is_hdmi, base_block_dtd, dtd_modes, reordered_vics, needs_display_id
    )
    extra_timings = allocation.extra_timings

    # Step 7: needs_cea_extension
    needs_cea_extension = is_hdmi or len(extra_timings) > 0 or len(reordered_vics) > 1

    # Step 8: CEA extension count
    cea_extension_count = 0
    if needs_cea_extension:
        first_cap = compute_first_block_dtd_capacity(
            state, hdmi_params, classification
        )
        if len(extra_timings) <= first_cap:
            cea_extension_count = 1
        else:
            cea_extension_count = 1 + math.ceil(
                (len(extra_timings) - first_cap) / 6
            )

    # Step 9: DisplayID block count
    DISPLAYID_FIRST_BLOCK_CAP = 3
    DISPLAYID_NEXT_BLOCK_CAP = 5
    if needs_display_id:
        display_id_block_count = (
            1
            + math.ceil(
                max(0, len(display_id_modes) - DISPLAYID_FIRST_BLOCK_CAP)
                / DISPLAYID_NEXT_BLOCK_CAP
            )
        )
    else:
        display_id_block_count = 0

    # Step 10: Block map and total
    data_extensions = cea_extension_count + display_id_block_count
    needs_block_map = is_hdmi and data_extensions >= 2
    total_extensions = data_extensions + (1 if needs_block_map else 0)

    # Step 11: Return plan
    return ExtensionPlan(
        cea_extension_count=cea_extension_count,
        display_id_block_count=display_id_block_count,
        needs_block_map=needs_block_map,
        total_extensions=total_extensions,
        needs_cea_extension=needs_cea_extension,
    )
