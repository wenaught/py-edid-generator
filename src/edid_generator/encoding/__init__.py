"""EDID binary orchestration — port of JS ``buildEdidBinary`` (L278–441).

Combines base-block building, mode classification, DTD allocation,
extension planning, CEA/DisplayID block assembly, block map, and binary
concatenation.
"""

from __future__ import annotations

import math

from dataclasses import replace

from ..classification import Classification, classify_modes
from ..constants import MAX_DTD_CLOCK_KHZ, VIC_STANDARD_TIMINGS, find_matching_vics
from ..planning import (
    allocate_dtd_timings,
    compute_first_block_dtd_capacity,
    compute_max_tmds_mhz,
    reorder_all_vics_for_dtd,
)
from ..timing import compute_checksum, compute_display_size_mm
from .base_block import build_base_block


def build_edid_binary(state: dict, all_timings: list[dict]) -> bytes:
    """Build a complete EDID binary (base block + extensions).

    Parameters
    ----------
    state:
        Generator state dict with keys ``mfgId``, ``iface``, ``colorDepth``,
        ``dpi``, ``hdr``, ``displayName``, ``audio``.
    all_timings:
        List of timing dicts (preferred first).

    Returns
    -------
    bytes
        Complete EDID binary.

    Raises
    ------
    Exception
        If no base block DTD could be determined.
    """
    # 1. Interface check
    is_hdmi = state["iface"] == "HDMI"

    # 2. Classify modes
    classification = classify_modes(all_timings, state["colorDepth"])

    # 3. Base-block DTD (L285–304)
    preferred = all_timings[0]
    preferred_fits = preferred["pixelClockKhz"] <= MAX_DTD_CLOCK_KHZ
    base_block_dtd = preferred if preferred_fits else classification.fallback_dtd
    dtd_matching_vic = None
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

    # 4. Reorder VICs (immutable — do NOT mutate classification)
    reordered_vics = reorder_all_vics_for_dtd(
        list(classification.all_vics), dtd_matching_vic
    )

    # Apply reordered all_vics to the classification (mirrors JS L306–311:
    # "classification.allVics = [dtdMatchingVic, ...allVics.filter(v => v !== dtdMatchingVic)]").
    # The JS mutates classification.allVics in-place; Python uses replace().
    if dtd_matching_vic:
        classification = replace(classification, all_vics=tuple(reordered_vics))

    # 5. No-DTD error
    if not base_block_dtd:
        raise Exception(
            f"Cannot generate EDID: preferred timing "
            f"{preferred['hActive']}x{preferred['vActive']}@{preferred['refreshRate']}Hz "
            f"exceeds DTD limit and no fallback could be computed"
        )

    # 6. HDMI params
    hdmi_params = (
        {
            "maxTmdsMhz": compute_max_tmds_mhz(
                all_timings, state["colorDepth"], classification
            ),
            "audioConfig": state.get("audio") or None,
        }
        if is_hdmi
        else None
    )

    # 7. Allocation
    alloc = allocate_dtd_timings(
        is_hdmi, base_block_dtd, classification.dtd_modes, reordered_vics,
        classification.needs_display_id,
    )
    extra_timings = alloc.extra_timings
    base_block_timings = alloc.base_block_timings

    # 8. Extension planning (inline to match JS L360–384)
    needs_cea = (
        is_hdmi
        or len(extra_timings) > 0
        or len(reordered_vics) > 1
    )
    cea_count = 0
    first_cap = 0
    if needs_cea:
        first_cap = compute_first_block_dtd_capacity(
            state, hdmi_params, classification
        )
        if len(extra_timings) <= first_cap:
            cea_count = 1
        else:
            cea_count = 1 + math.ceil((len(extra_timings) - first_cap) / 6)

    # DisplayID block count
    DISPLAYID_FIRST_BLOCK_CAP = 3
    DISPLAYID_NEXT_BLOCK_CAP = 5
    display_count = 0
    if classification.needs_display_id:
        display_count = (
            1
            + math.ceil(
                max(0, len(classification.display_id_modes) - DISPLAYID_FIRST_BLOCK_CAP)
                / DISPLAYID_NEXT_BLOCK_CAP
            )
        )

    data_extensions = cea_count + display_count
    needs_block_map = is_hdmi and data_extensions >= 2
    total_ext = data_extensions + (1 if needs_block_map else 0)

    # 9. Compute display size once (reused for DTDs and block map)
    display_size_mm = compute_display_size_mm(preferred, state["dpi"])

    # 10. Early return when no extensions needed
    if total_ext == 0:
        base_block = build_base_block(
            state, base_block_timings, 0, all_timings, classification, 0
        )
        return base_block

    # 11. Build base block
    base_block = build_base_block(
        state, base_block_timings, total_ext, all_timings, classification, 0
    )

    # 12. Build blocks list
    blocks = [base_block]
    extension_blocks = []

    # 13. CEA extension blocks (lazy import — T10 module)
    if cea_count > 0:
        from ..encoding.cea_extension import build_cea_extension_block

        timing_idx = 0
        for i in range(cea_count):
            cap = first_cap if i == 0 else 6
            block_timings = extra_timings[timing_idx : timing_idx + cap]
            timing_idx += cap
            extension_blocks.append(
                build_cea_extension_block(
                    block_timings, display_size_mm, i == 0,
                    state, hdmi_params, classification,
                )
            )

    # 14. DisplayID extension blocks (lazy import — T10 module)
    if display_count > 0:
        from ..encoding.display_id import build_display_id_extension_block

        did_idx = 0
        for i in range(display_count):
            cap = DISPLAYID_FIRST_BLOCK_CAP if i == 0 else DISPLAYID_NEXT_BLOCK_CAP
            block_timings = classification.display_id_modes[did_idx : did_idx + cap]
            did_idx += cap
            did_ext_count = (display_count - 1) if i == 0 else 0
            extension_blocks.append(
                build_display_id_extension_block(
                    block_timings, preferred, display_size_mm,
                    i == 0, did_ext_count,
                )
            )

    # 15. Block map (EDID 1.3 needs it when 2+ data extensions)
    if needs_block_map:
        block_map = bytearray(128)
        block_map[0] = 0xF0
        for i, eb in enumerate(extension_blocks):
            block_map[1 + i] = eb[0]
        block_map[127] = compute_checksum(block_map)
        blocks.append(bytes(block_map))

    blocks.extend(extension_blocks)
    return b"".join(blocks)
