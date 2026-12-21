"""DisplayPort bandwidth analysis.

Link rates, lane counts, bandwidth computation, and mode filtering for
DisplayPort connections.

.. py:currentmodule:: edid_generator.dp_bandwidth

.. data:: DP_LINK_RATES

    List of DisplayPort link rate dicts with ``name``, ``rawGbps``,
    and ``effectiveGbps`` keys.

.. data:: DP_LANE_COUNTS

    List of supported lane counts (1, 2, 4).
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Link rates and lane counts
# ---------------------------------------------------------------------------

DP_LINK_RATES: list[dict[str, Any]] = [
    {"name": "RBR", "rawGbps": 1.62, "effectiveGbps": 1.296},  # 1.62 x 0.8
    {"name": "HBR", "rawGbps": 2.7, "effectiveGbps": 2.16},
    {"name": "HBR2", "rawGbps": 5.4, "effectiveGbps": 4.32},
    {"name": "HBR3", "rawGbps": 8.1, "effectiveGbps": 6.48},
]

DP_LANE_COUNTS: list[int] = [1, 2, 4]


# ---------------------------------------------------------------------------
# compute_dp_bandwidth
# ---------------------------------------------------------------------------

def compute_dp_bandwidth(pixel_clock_khz: int, color_depth: int) -> float:
    """Compute required DisplayPort bandwidth in Gbps.

    Formula: ``pixelClockKhz * 1000 * colorDepth * 3 / 1e9``

    :param pixel_clock_khz: Pixel clock in kHz.
    :param color_depth: Bits per component (6, 8, 10, or 12).
    :returns: Required bandwidth in Gbps.
    :rtype: float
    """
    return pixel_clock_khz * 1000 * color_depth * 3 / 1e9


# ---------------------------------------------------------------------------
# find_min_dp_config
# ---------------------------------------------------------------------------

def find_min_dp_config(required_gbps: float) -> dict[str, Any] | None:
    """Find minimum DP lane/rate configuration for the required bandwidth.

    Iterates link rates low→high then lane counts 1→4, returning the first
    match (best-effort minimisation).

    :param required_gbps: Required bandwidth in Gbps.
    :returns: Dict with ``lanes``, ``rate``, and ``availableGbps`` keys,
        or ``None`` if no configuration meets the requirement.
    :rtype: dict or None
    """
    for rate in DP_LINK_RATES:
        for lanes in DP_LANE_COUNTS:
            available = lanes * rate["effectiveGbps"]
            if available >= required_gbps:
                return {"lanes": lanes, "rate": rate, "availableGbps": available}
    return None


# ---------------------------------------------------------------------------
# analyze_dp_modes
# ---------------------------------------------------------------------------

def analyze_dp_modes(modes: list[dict], color_depth: int) -> dict[str, Any]:
    """Analyze a list of modes for DP bandwidth requirements.

    :param modes:
        List of dicts with keys ``width``, ``height``, ``rate``,
        ``pixelClockKhz``.
    :param color_depth: Bits per component.
    :returns: Dict with ``results`` and ``worstCase`` keys. Each result
        entry has ``width``, ``height``, ``rate``, ``pixelClockMhz``,
        ``requiredGbps``, ``config``.
    :rtype: dict
    """
    results: list[dict[str, Any]] = []
    worst_case: dict[str, Any] | None = None

    for mode in modes:
        required_gbps = compute_dp_bandwidth(mode["pixelClockKhz"], color_depth)
        config = find_min_dp_config(required_gbps)
        entry: dict[str, Any] = {
            "width": mode["width"],
            "height": mode["height"],
            "rate": mode["rate"],
            "pixelClockMhz": mode["pixelClockKhz"] / 1000,
            "requiredGbps": required_gbps,
            "config": config,
        }
        results.append(entry)
        if worst_case is None or required_gbps > worst_case["requiredGbps"]:
            worst_case = entry

    return {"results": results, "worstCase": worst_case}
