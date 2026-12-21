"""Mode-selection session core (TUI-free).

Stateful session for selecting display resolutions, refresh rates, and
preferred mode. Returns rich result objects so the TUI adapter can map
them to prompts.

VIC tracking and SVD rollback are implemented exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .classification import Classification, find_preferred_fallback
from .constants import (
    FRL_LEVELS,
    MAX_DTD_CLOCK_KHZ,
    MAX_SVD_VICS,
    REFRESH_RATE_PRESETS,
    find_matching_vics,
    get_vic_rates_for_resolution,
    get_vic_resolutions,
)
from .timing import compute_timing

# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------


@dataclass
class AddModeResult:
    """Return value of :meth:`ModeSelectionSession.add_mode`.

    :param ok: Whether the mode was successfully added.
    :param reason: Failure reason if not ok, otherwise ``None``.
    :param timings: List of timing dicts for the added mode.
    :param new_vics: List of new VIC numbers added.
    """

    ok: bool
    reason: str | None = None
    timings: list[dict] = field(default_factory=list)
    new_vics: list[int] = field(default_factory=list)


@dataclass
class PrefResult:
    """Return value of :meth:`ModeSelectionSession.choose_preferred`.

    :param ok: Whether the preferred mode is valid.
    :param reason: Failure reason if not ok, otherwise ``None``.
    :param fallback: Fallback timing dict if clock exceeds DTD limit.
    :param preferred_timing: The chosen preferred timing dict.
    """

    ok: bool
    reason: str | None = None
    fallback: dict | None = None
    preferred_timing: dict | None = None


# ---------------------------------------------------------------------------
# ModeSelectionSession
# ---------------------------------------------------------------------------


class ModeSelectionSession:
    """Stateful selection session for the mode-selection flow.

    Attributes exposed for inspection (the TUI adapter reads these).

    :param added_vic_set: Set of VIC numbers already added (default {1}).
    :param current_vic_count: Current VIC count (default 1).
    :param selected_modes: List of selected mode dicts.
    :param all_timings: Flat list of all timing dicts.
    """

    def __init__(
        self,
        added_vic_set: set[int] | None = None,
        current_vic_count: int = 1,
        selected_modes: list[dict] | None = None,
        all_timings: list[dict] | None = None,
    ) -> None:
        self.added_vic_set: set[int] = added_vic_set if added_vic_set is not None else {1}
        self.current_vic_count: int = current_vic_count
        self.selected_modes: list[dict] = selected_modes if selected_modes is not None else []
        self.all_timings: list[dict] = all_timings if all_timings is not None else []
        self._preferred_idx: int | None = None

    # ------------------------------------------------------------------
    # resolution_options
    # ------------------------------------------------------------------

    def resolution_options(self) -> list[dict[str, Any]]:
        """Build resolution picker options.

        Returns a list of dicts with keys ``"value"``, ``"label"``, and
        ``"hint"``.  Appends a ``"custom"`` entry and, when
        ``selected_modes`` is non-empty, a ``"done"`` entry (with empty
        ``"hint"`` to keep the shape uniform).
        """
        res_options: list[dict[str, Any]] = []
        vic_resolutions = get_vic_resolutions()

        for preset in vic_resolutions:
            already_selected = any(
                m["width"] == preset["width"] and m["height"] == preset["height"]
                for m in self.selected_modes
            )
            label = (
                f"{preset['label']}  [already added]" if already_selected else preset["label"]
            )
            hint = "skip" if already_selected else "VIC"
            res_options.append(
                {
                    "value": f"{preset['width']}x{preset['height']}",
                    "label": label,
                    "hint": hint,
                }
            )

        res_options.append(
            {"value": "custom", "label": "Custom resolution...", "hint": "DTD/DisplayID"}
        )

        if self.selected_modes:
            res_options.append(
                {"value": "done", "label": "Done - generate EDID", "hint": ""}
            )

        return res_options

    # ------------------------------------------------------------------
    # rate_options
    # ------------------------------------------------------------------

    def rate_options(self, width: int, height: int) -> tuple[list[dict[str, Any]], list[int]]:
        """Build refresh-rate picker options.

        Returns ``(options, default_rates)`` where *options* is a list of
        dicts with ``"value"``, ``"label"``, and optional ``"hint"`` keys,
        and *default_rates* is the list of initial checkmark values for the
        multi-select UI.

        :param width: Horizontal active pixels.
        :param height: Vertical active lines.
        :returns: Tuple of (options list, default rates list).
        :rtype: tuple[list[dict], list[int]]
        """
        vic_rates = get_vic_rates_for_resolution(width, height)
        is_vic_resolution = len(vic_rates) > 0

        rate_options: list[dict[str, Any]] = []

        if is_vic_resolution:
            for r in vic_rates:
                vics = find_matching_vics(width, height, r)
                rate_options.append(
                    {
                        "value": r,
                        "label": f"{r} Hz",
                        "hint": f"VIC {', '.join(map(str, vics))}",
                    }
                )
            rate_options.append(
                {"value": "custom", "label": "Custom rate...", "hint": "DTD/DisplayID"}
            )
            default_rates: list[int] = [60] if 60 in vic_rates else [vic_rates[-1]]
        else:
            for r in REFRESH_RATE_PRESETS:
                rate_options.append(
                    {"value": r, "label": f"{r} Hz"}
                )
            rate_options.append(
                {"value": "custom", "label": "Custom rate..."}
            )
            default_rates = [60]

        return rate_options, default_rates

    # ------------------------------------------------------------------
    # add_mode
    # ------------------------------------------------------------------

    def add_mode(
        self, width: int, height: int, rates: list[int] | list[float]
    ) -> AddModeResult:
        """Add a mode (width×height at multiple rates) to the session.

        Implements VIC tracking and SVD rollback.

        :param width: Horizontal active pixels.
        :param height: Vertical active lines.
        :param rates: List of refresh rates in Hz.
        :returns: AddModeResult with success/failure info.
        :rtype: AddModeResult
        """
        # Compute timings
        mode_timings: list[dict] = []
        for rate in rates:
            timing = compute_timing(width, height, rate)
            timing["width"] = width
            timing["height"] = height
            mode_timings.append({"rate": rate, "timing": timing})
            self.all_timings.append(timing)

        if not mode_timings:
            return AddModeResult(ok=False, reason="No valid rates")

        # VIC tracking
        new_vics: list[int] = []
        for mt in mode_timings:
            vics = find_matching_vics(width, height, mt["rate"])
            if vics:
                for v in vics:
                    if v not in self.added_vic_set:
                        self.added_vic_set.add(v)
                        new_vics.append(v)

        current_vic_count = len(self.added_vic_set)

        # SVD rollback
        if current_vic_count > MAX_SVD_VICS:
            reason = (
                f"SVD overflow: {current_vic_count}/{MAX_SVD_VICS} VICs. "
                f"Cannot add this mode. Remove some rates or use "
                f"custom (non-VIC) rates."
            )
            # Rollback VICs
            for v in new_vics:
                self.added_vic_set.discard(v)
            self.current_vic_count = len(self.added_vic_set)
            # Remove timings (remove first occurrence)
            for mt in mode_timings:
                t = mt["timing"]
                idx = -1
                for i, existing in enumerate(self.all_timings):
                    if existing is t:
                        idx = i
                        break
                if idx != -1:
                    self.all_timings.pop(idx)
            return AddModeResult(ok=False, reason=reason, timings=mode_timings, new_vics=new_vics)

        # Success — sync session state
        self.current_vic_count = current_vic_count
        self.selected_modes.append(
            {"width": width, "height": height, "rates": mode_timings}
        )
        return AddModeResult(ok=True, timings=mode_timings, new_vics=new_vics)

    # ------------------------------------------------------------------
    # summary_lines
    # ------------------------------------------------------------------

    def summary_lines(self) -> list[str]:
        """Human-readable summary of selected modes.

        :returns: List of summary strings, one per selected mode.
        :rtype: list[str]
        """
        lines: list[str] = []
        for mode in self.selected_modes:
            rate_str = ", ".join(f"{mt['rate']}Hz" for mt in mode["rates"])
            lines.append(f"  {mode['width']}x{mode['height']} @ {rate_str}")
        return lines

    # ------------------------------------------------------------------
    # choose_preferred
    # ------------------------------------------------------------------

    def choose_preferred(self, preferred_idx: int) -> PrefResult:
        """Validate a candidate preferred mode index.

        For the multi-timing case, validates that the chosen timing's clock
        ≤ 655 MHz or has a valid fallback DTD. For the single-timing case,
        same check applies.

        Stores the chosen index internally so ``ordered_timings`` knows
        which index to rotate around.

        :param preferred_idx: Index of the candidate preferred timing.
        :returns: PrefResult with validation outcome.
        :rtype: PrefResult
        """
        # Multi-timing validation
        if len(self.all_timings) > 1:
            chosen_timing = self.all_timings[preferred_idx]
            if chosen_timing["pixelClockKhz"] > MAX_DTD_CLOCK_KHZ:
                fallback = find_preferred_fallback(
                    chosen_timing["hActive"], chosen_timing["vActive"]
                )
                if not fallback:
                    return PrefResult(
                        ok=False,
                        reason=(
                            f"{chosen_timing['hActive']}x{chosen_timing['vActive']} "
                            f"cannot be preferred: no fallback DTD possible "
                            f"(all clocks > 655 MHz)"
                        ),
                        preferred_timing=chosen_timing,
                    )
                # With fallback, validation passes — cache and return
                self._preferred_idx = preferred_idx
                return PrefResult(ok=True, fallback=fallback, preferred_timing=chosen_timing)
        else:
            # Single-timing case
            chosen_timing = self.all_timings[0]
            if chosen_timing["pixelClockKhz"] > MAX_DTD_CLOCK_KHZ:
                fallback = find_preferred_fallback(
                    chosen_timing["hActive"], chosen_timing["vActive"]
                )
                if not fallback:
                    return PrefResult(
                        ok=False,
                        reason=(
                            f"{chosen_timing['hActive']}x{chosen_timing['vActive']} "
                            f"cannot have a preferred DTD "
                            f"(clock > 655 MHz). EDID will use builder fallback."
                        ),
                        preferred_timing=chosen_timing,
                    )
                else:
                    return PrefResult(
                        ok=True,
                        fallback=fallback,
                        preferred_timing=chosen_timing,
                    )
            else:
                return PrefResult(
                    ok=True,
                    preferred_timing=chosen_timing,
                )

        # Validation passed — store the index
        self._preferred_idx = preferred_idx

        # High-clock multi-timing: cache fallback result
        fallback: dict | None = None
        if chosen_timing["pixelClockKhz"] > MAX_DTD_CLOCK_KHZ:
            fallback = find_preferred_fallback(
                chosen_timing["hActive"], chosen_timing["vActive"]
            )

        return PrefResult(ok=True, fallback=fallback, preferred_timing=chosen_timing)

    # ------------------------------------------------------------------
    # default_preferred_index
    # ------------------------------------------------------------------

    def default_preferred_index(self, excluded_indices: set[int] | None = None) -> int:
        """Compute the default preferred index.

        Sorts by pixel count (hActive × vActive) descending, then
        refreshRate descending, skipping excluded indices.

        :param excluded_indices: Indices to skip when computing default.
        :returns: Default preferred index.
        :rtype: int
        """
        if excluded_indices is None:
            excluded_indices = set()

        valid = [
            (i, t)
            for i, t in enumerate(self.all_timings)
            if i not in excluded_indices
        ]
        valid.sort(key=lambda x: (x[1]["hActive"] * x[1]["vActive"], x[1]["refreshRate"]), reverse=True)
        return valid[0][0] if valid else 0

    # ------------------------------------------------------------------
    # ordered_timings
    # ------------------------------------------------------------------

    def ordered_timings(self, preferred_idx: int) -> list[dict]:
        """Return timings with the preferred one first.

        :param preferred_idx: Index of the preferred timing.
        :returns: Timings list with preferred timing first.
        :rtype: list[dict]
        """
        preferred = self.all_timings[preferred_idx]
        return [preferred] + [
            t for i, t in enumerate(self.all_timings) if i != preferred_idx
        ]

    # ------------------------------------------------------------------
    # encoding_summary
    # ------------------------------------------------------------------

    def encoding_summary(
        self, classification: Classification, current_vic_count: int
    ) -> list[str]:
        """Build encoding strategy lines.

        :param classification: Classification of timing modes.
        :param current_vic_count: Current VIC count.
        :returns: List of encoding strategy strings.
        :rtype: list[str]
        """
        lines: list[str] = [f"  SVD count: {current_vic_count}/{MAX_SVD_VICS}"]

        for vm in classification.vic_modes:
            vic_str = ", ".join(map(str, vm["vics"]))
            label = (
                f"{vm['timing']['hActive']}x{vm['timing']['vActive']}@"
                f"{vm['timing']['refreshRate']}Hz"
            )
            lines.append(f"  {label}  → VIC {vic_str} (SVD)")

        for dt in classification.dtd_modes:
            label = (
                f"{dt['hActive']}x{dt['vActive']}@{dt['refreshRate']}Hz"
            )
            lines.append(
                f"  {label}  → DTD "
                f"({(dt['pixelClockKhz'] / 1000):.1f} MHz)"
            )

        for di in classification.display_id_modes:
            label = (
                f"{di['hActive']}x{di['vActive']}@{di['refreshRate']}Hz"
            )
            lines.append(
                f"  {label}  → DisplayID Type VII "
                f"({(di['pixelClockKhz'] / 1000):.1f} MHz)"
            )

        if classification.needs_frl:
            fl = FRL_LEVELS[classification.frl_level]
            lines.append(
                f"  FRL Level {fl['level']} "
                f"({fl['lanes']}x{fl['rateGbps']} Gbps = "
                f"{fl['bandwidthGbps']} Gbps)"
            )

        if classification.fallback_dtd:
            fb = classification.fallback_dtd
            lines.append(
                f"  Base block DTD: "
                f"{fb['hActive']}x{fb['vActive']}@{fb['refreshRate']}Hz (fallback)"
            )

        return lines

    # ------------------------------------------------------------------
    # default_filename
    # ------------------------------------------------------------------

    def default_filename(self, preferred_timing: dict) -> str:
        """Generate default output filename.

        :param preferred_timing: Preferred timing dict.
        :returns: Default filename string.
        :rtype: str
        """
        return f"{preferred_timing['hActive']}x{preferred_timing['vActive']}.bin"
