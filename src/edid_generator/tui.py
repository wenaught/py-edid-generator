#!/usr/bin/env python3
"""TUI wizard — ``questionary`` + ``rich`` adapter over the mode-selection core.

Port of ``generate-edid.mjs`` (L99–546).  The wizard asks the user through
interactive prompts for display name, manufacturer ID, interface, colour
depth, DPI, then loops for mode selection, preferred mode choice, output
filename, and confirmation.  Finally it builds the EDID binary, writes the
file, optionally validates with ``edid-decode``, and prints usage notes.

Public API
----------
run_wizard : int — exit code (0 success / cancel, 1 nothing to generate).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import questionary
from questionary import Choice
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

# ---------------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------------

EXIT_SUCCESS = 0
EXIT_NO_MODES = 1

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class WizardCancel(Exception):
    """Raised when the user cancels the wizard (Ctrl+C or explicit cancel)."""

    def __init__(self) -> None:
        super().__init__("Operation cancelled.")


# ---------------------------------------------------------------------------
# Rich console (used throughout)
# ---------------------------------------------------------------------------

_console = Console()


def _banner(title: str) -> None:
    """Print an intro banner (mirrors ``p.intro``)."""
    _console.print(
        Panel(
            title,
            style="bold cyan",
            border_style="cyan",
            padding=(0, 2),
        )
    )


def _outro(msg: str) -> None:
    """Print an outro panel (mirrors ``p.outro``)."""
    _console.print(
        Panel(
            msg,
            style="bold green",
            border_style="green",
            padding=(0, 2),
        )
    )


def _note(msg: str, title: str = "") -> None:
    """Print a note panel (mirrors ``p.note``)."""
    _console.print(
        Panel(
            msg,
            title=title or None,
            border_style="blue",
            padding=(0, 1),
        )
    )


def _log_error(msg: str) -> None:
    _console.print(f"[red]{msg}[/red]")


def _log_warn(msg: str) -> None:
    _console.print(f"[yellow]{msg}[/yellow]")


def _log_info(msg: str) -> None:
    _console.print(f"[dim]{msg}[/dim]")


def _log_success(msg: str) -> None:
    _console.print(f"[green]{msg}[/green]")


# ---------------------------------------------------------------------------
# Helper: cancel handler
# ---------------------------------------------------------------------------


def _handle_cancel(value: Any, *, default: Any = None) -> Any:
    """Handle questionary cancel → raise WizardCancel.

    questionary returns ``None`` on explicit cancel and raises
    ``KeyboardInterrupt`` / ``EOFError`` when stdin is not a TTY.
    """
    if value is None:
        raise WizardCancel()
    return value


# ---------------------------------------------------------------------------
# DP bandwidth warning  — port of showDpBandwidthWarning (L27–83)
#
# The actual analysis logic lives in dp_bandwidth.py (Task 12).  We import
# lazily inside the function so T11 works before that module exists.
# ---------------------------------------------------------------------------


def show_dp_bandwidth_warning(selected_modes: list[dict], color_depth: int) -> None:
    """Show DP bandwidth requirements for the selected modes.

    Ports ``showDpBandwidthWarning`` from the JS wizard verbatim.  The
    underlying ``analyze_dp_modes`` function lives in ``dp_bandwidth.py``
    (Task 12) and is imported lazily.
    """
    from edid_generator.constants import VIC_TABLE, find_matching_vics

    MAX_DP14_GBPS = 4 * 6.48  # 4 lanes × HBR3 = 25.92 Gbps

    # Flatten selectedModes into per-rate entries with best-available clock
    flat_modes: list[dict[str, Any]] = []
    for mode in selected_modes:
        for rate_entry in mode["rates"]:
            rate = rate_entry["rate"]
            timing = rate_entry["timing"]
            vics = find_matching_vics(mode["width"], mode["height"], rate)
            clock_khz: int = timing["pixelClockKhz"]  # CVT default
            if vics:
                clock_khz = VIC_TABLE[vics[0]]["clockKhz"]  # Use standard VIC clock
            flat_modes.append(
                {
                    "width": mode["width"],
                    "height": mode["height"],
                    "rate": rate,
                    "pixelClockKhz": clock_khz,
                }
            )

    # Lazy import of analyze_dp_modes from dp_bandwidth (Task 12)
    try:
        from edid_generator.dp_bandwidth import analyze_dp_modes

        result = analyze_dp_modes(flat_modes, color_depth)
        results = result["results"]
        worst_case = result["worstCase"]
    except ImportError:
        # dp_bandwidth.py does not exist yet (T12); skip warning gracefully
        return

    if not worst_case:
        return

    # Build lines
    lines: list[str] = []
    for r in results:
        mode_str = f"{r['width']}x{r['height']} @ {r['rate']} Hz".ljust(22)
        bw_str = f"{r['requiredGbps']:.1f} Gbps".rjust(10)
        if r.get("config"):
            wc = r["config"]
            lines.append(
                f"  {mode_str} {bw_str}  →  {wc['lanes']} lanes × {wc['rate']['name']}"
            )
        else:
            lines.append(f"  {mode_str} {bw_str}  →  EXCEEDS DP 1.4")

    lines.append("")
    if worst_case.get("config"):
        wc = worst_case["config"]
        lines.append(
            f"  Your dummy plug must support: {wc['lanes']} lanes × {wc['rate']['name']} ({wc['availableGbps']:.1f} Gbps)"
        )
        lines.append(
            f"  (required by {worst_case['width']}x{worst_case['height']} @ {worst_case['rate']} Hz)"
        )
    else:
        lines.append(
            f"  WARNING: {worst_case['width']}x{worst_case['height']} @ {worst_case['rate']} Hz exceeds DP 1.4 max bandwidth"
        )
        lines.append(
            "  Consider DP 2.0 or enable Display Stream Compression (DSC)"
        )

    _note("\n".join(lines), "DisplayPort bandwidth requirements")

    # Practical dummy plug tips
    tip_lines: list[str] = []
    if not worst_case.get("config") or worst_case["requiredGbps"] > MAX_DP14_GBPS:
        tip_lines.append(
            "This mode EXCEEDS DisplayPort 1.4 — you need a DP 2.0 plug or DSC support. "
            "Look for plugs labeled '4K@120Hz' or '8K@60Hz'. "
            "DP 2.0 dummy plugs are extremely rare and very expensive."
        )
    elif (
        worst_case.get("config")
        and worst_case["config"]["lanes"] == 4
        and worst_case["config"]["rate"]["name"] == "HBR3"
    ):
        tip_lines.append(
            "Look for plugs labeled 'DP 1.4 HBR3' or '4K@60Hz HDR' — these are rare and expensive."
        )
    elif (
        worst_case.get("config")
        and worst_case["config"]["lanes"] == 4
        and worst_case["config"]["rate"]["name"] == "HBR2"
    ):
        tip_lines.append(
            "Look for plugs labeled '4K@60Hz' — most common mid-range plugs."
        )
    else:
        tip_lines.append("Most basic DP dummy plugs (even '1080p' models) should work.")

    tip_lines.append(
        "Typical cheap plugs on Amazon/AliExpress max out at 2 lanes × HBR2 (~8.6 Gbps, "
        "enough for 4K@30Hz). For 4K@60Hz+ you need a plug explicitly rated for it."
    )
    tip_lines.append(
        "Note: DSC (Display Stream Compression) is not considered in this calculation."
    )
    _log_warn("\n".join(tip_lines))


# ---------------------------------------------------------------------------
# Main wizard
# ---------------------------------------------------------------------------


def run_wizard() -> int:
    """Run the EDID generator wizard (port of JS ``main``).

    Returns
    -------
    int
        Exit code: 0 on success / cancel, 1 when nothing to generate.
    """
    from edid_generator.classification import classify_modes
    from edid_generator.constants import AUDIO_CONFIGS, MAX_SVD_VICS, FRL_LEVELS
    from edid_generator.encoding import build_edid_binary
    from edid_generator.mode_selection import ModeSelectionSession

    _banner("EDID 1.4 Generator")

    has_edid_decode = shutil.which("edid-decode") is not None

    # ---- Display name --------------------------------------------------
    display_name = _handle_cancel(
        questionary.text(
            "Display name (max 13 chars)",
            placeholder="Custom",
            default="Custom",
            validate=lambda v: (
                None if not v or len(v) <= 13
                else "Name must be 13 characters or less"
            ),
        ).ask()
    )

    # ---- Manufacturer ID -----------------------------------------------
    mfg_id = _handle_cancel(
        questionary.text(
            "Manufacturer ID (3 uppercase letters)",
            placeholder="LNX",
            default="LNX",
            validate=lambda v: (
                None if not v or re.fullmatch(r"[A-Z]{3}", v)
                else "Must be exactly 3 uppercase letters"
            ),
        ).ask()
    )

    # ---- Interface -----------------------------------------------------
    iface = _handle_cancel(
        questionary.select(
            "Display interface",
            choices=[
                Choice("HDMI", "HDMI"),
                Choice("DisplayPort", "DisplayPort"),
            ],
        ).ask()
    )

    # ---- Color depth ---------------------------------------------------
    color_depth = _handle_cancel(
        questionary.select(
            "Color bit depth",
            choices=[
                Choice(8, "8 bpc (default)"),
                Choice(6, "6 bpc"),
                Choice(10, "10 bpc"),
                Choice(12, "12 bpc"),
            ],
        ).ask()
    )

    # ---- HDR (only for 10bpc+) -----------------------------------------
    hdr = False
    if color_depth >= 10:
        hdr = _handle_cancel(
            questionary.confirm("Enable HDR10 support?").ask()
        ) or False

    # ---- Audio (HDMI only) ---------------------------------------------
    audio: dict | None = None
    if iface == "HDMI":
        audio_choice = _handle_cancel(
            questionary.select(
                "Audio support",
                choices=[
                    Choice("none", "None"),
                    Choice("stereo", "2-channel stereo (LPCM)"),
                    Choice("surround51", "5.1 surround (LPCM)"),
                    Choice("surround71", "7.1 surround (LPCM)"),
                ],
            ).ask()
        )
        if audio_choice != "none":
            audio = AUDIO_CONFIGS.get(audio_choice)

    # ---- DPI -----------------------------------------------------------
    dpi_str = _handle_cancel(
        questionary.text(
            "DPI (dots per inch)",
            placeholder="96",
            default="96",
            validate=lambda v: (
                None
                if not v
                else (
                    None
                    if 1 <= int(v) <= 600
                    else "DPI must be between 1 and 600"
                )
            ),
        ).ask()
    )
    dpi = int(dpi_str)

    # ---- Mode selection loop -------------------------------------------
    session = ModeSelectionSession()

    from edid_generator.constants import find_matching_vics

    while True:
        # Build resolution picker options
        res_options = session.resolution_options()

        choices_for_res = [
            Choice(opt["value"], Text(f"{opt['label']}  {opt['hint']}".rstrip()))
            for opt in res_options
        ]

        res_choice = _handle_cancel(
            questionary.select(
                f"Select resolution ({len(session.selected_modes)} added, {session.current_vic_count}/{MAX_SVD_VICS} VICs)",
                choices=choices_for_res,
            ).ask()
        )

        if res_choice == "done":
            break

        # Custom or preset resolution
        if res_choice == "custom":
            width_str = _handle_cancel(
                questionary.text(
                    "Horizontal resolution (pixels)",
                    validate=lambda v: (
                        None if 64 <= int(v) <= 15360 else "Width must be 64-15360"
                    ),
                ).ask()
            )
            width = int(width_str)

            height_str = _handle_cancel(
                questionary.text(
                    "Vertical resolution (pixels)",
                    validate=lambda v: (
                        None if 64 <= int(v) <= 8640 else "Height must be 64-8640"
                    ),
                ).ask()
            )
            height = int(height_str)
        else:
            w, h = res_choice.split("x")
            w, h = int(w), int(h)
            if any(m["width"] == w and m["height"] == h for m in session.selected_modes):
                _log_warn(f"{res_choice} is already added. Pick a different resolution.")
                continue
            width, height = w, h

        # Refresh rate selection
        rate_options, default_rates = session.rate_options(width, height)

        rate_choices = [
            Choice(opt["value"], Text(f"{opt['label']}  {opt.get('hint', '')}".rstrip()))
            for opt in rate_options
        ]

        rate_selected = _handle_cancel(
            questionary.checkbox(
                f"Select refresh rates for {width}x{height}",
                choices=rate_choices,
                default=default_rates,
            ).ask()
        )

        if not rate_selected:
            _log_error(f"No valid rates for {width}x{height}")
            continue

        # Collect rates (skip "custom" marker)
        rates: list[int | float] = []
        for rc in rate_selected:
            if rc == "custom":
                custom_rate_str = _handle_cancel(
                    questionary.text(
                        "Custom refresh rate (Hz)",
                        validate=lambda v: (
                            None if 1 <= float(v) <= 500 else "Rate must be 1-500 Hz"
                        ),
                    ).ask()
                )
                rates.append(float(custom_rate_str))
            else:
                rates.append(rc)

        # Add mode through session
        result = session.add_mode(width, height, rates)

        if not result.ok:
            if "SVD overflow" in result.reason:
                _log_error(result.reason)
            continue

        # Show encoding info per rate
        for rate_entry in result.timings:
            timing = rate_entry["timing"]
            rate = rate_entry["rate"]
            vics = find_matching_vics(width, height, rate)
            if vics:
                _log_info(
                    f"  {width}x{height}@{rate}Hz → VIC {', '.join(map(str, vics))}"
                )
            elif timing["pixelClockKhz"] <= 655350:
                _log_info(
                    f"  {width}x{height}@{rate}Hz → DTD ({timing['pixelClockKhz'] / 1000:.1f} MHz)"
                )
            else:
                _log_info(
                    f"  {width}x{height}@{rate}Hz → DisplayID ({timing['pixelClockKhz'] / 1000:.1f} MHz)"
                )

        _log_success(
            f"Added {width}x{height} @ "
            f"{', '.join(f'{r}Hz' for r in rates)} "
            f"({session.current_vic_count}/{MAX_SVD_VICS} VICs)"
        )

        if session.current_vic_count > MAX_SVD_VICS - 5:
            _log_warn(
                f"Approaching SVD limit: "
                f"{session.current_vic_count}/{MAX_SVD_VICS} VICs used"
            )

    # ---- Nothing to generate check -------------------------------------
    if not session.all_timings:
        _log_error("No modes selected.")
        _outro("Nothing to generate.")
        return EXIT_NO_MODES

    # ---- Summary -------------------------------------------------------
    _note("\n".join(session.summary_lines()), "Selected modes")

    # ---- DP bandwidth warning (DisplayPort only) -----------------------
    if iface == "DisplayPort":
        show_dp_bandwidth_warning(session.selected_modes, color_depth)

    # ---- Preferred mode selection --------------------------------------
    preferred_idx = 0

    if len(session.all_timings) > 1:
        invalid_indices: set[int] = set()
        preferred_valid = False

        while not preferred_valid:
            timing_options = []
            for i, t in enumerate(session.all_timings):
                hint = ""
                if i in invalid_indices:
                    hint = "not selectable as preferred"
                elif i == 0:
                    hint = "first added"
                timing_options.append(
                    {
                        "value": i,
                        "label": f"{t['hActive']}x{t['vActive']} @ {t['refreshRate']} Hz",
                        "hint": hint,
                    }
                )

            # Default: highest resolution, then highest refresh rate
            valid_options = [
                o for o in timing_options if o["value"] not in invalid_indices
            ]
            valid_options.sort(
                key=lambda o: (
                    session.all_timings[o["value"]]["hActive"]
                    * session.all_timings[o["value"]]["vActive"],
                    session.all_timings[o["value"]]["refreshRate"],
                ),
                reverse=True,
            )
            default_preferred = valid_options[0]["value"] if valid_options else 0

            timing_choices = [
                Choice(o["value"], Text(f"{o['label']}  {o['hint']}".rstrip()))
                for o in timing_options
            ]

            preferred_idx = _handle_cancel(
                questionary.select(
                    "Select preferred (native) mode",
                    choices=timing_choices,
                    default=default_preferred,
                ).ask()
            )

            # Validate preferred
            pref_result = session.choose_preferred(preferred_idx)
            if pref_result.ok:
                preferred_valid = True
                if pref_result.fallback:
                    fb = pref_result.fallback
                    pt = pref_result.preferred_timing
                    _log_info(
                        f"Preferred DTD will use fallback: "
                        f"{pt['hActive']}x{pt['vActive']}@{fb['refreshRate']}Hz "
                        f"({fb['pixelClockKhz'] / 1000:.1f} MHz)"
                    )
            else:
                invalid_indices.add(preferred_idx)
                _log_error(pref_result.reason)

    else:
        # Single timing — validate it too
        t = session.all_timings[0]
        if t["pixelClockKhz"] > 655350:
            from edid_generator.timing import compute_timing

            fb = None
            for rate in (60, 50, 48, 30, 24):
                fb = compute_timing(t["hActive"], t["vActive"], rate)
                if fb["pixelClockKhz"] <= 655350:
                    fb = fb
                    break
            else:
                fb = None
            if fb is None:
                _log_warn(
                    f"{t['hActive']}x{t['vActive']} cannot have a preferred DTD "
                    f"(clock > 655 MHz). EDID will use builder fallback."
                )
            else:
                _log_info(
                    f"Preferred DTD will use fallback: "
                    f"{t['hActive']}x{t['vActive']}@{fb['refreshRate']}Hz "
                    f"({fb['pixelClockKhz'] / 1000:.1f} MHz)"
                )

    # Preferred timing
    preferred = session.all_timings[preferred_idx]

    # Reorder timings: preferred first
    ordered_timings = [preferred] + [
        t for i, t in enumerate(session.all_timings) if i != preferred_idx
    ]

    # ---- Classification & encoding summary -----------------------------
    classification = classify_modes(ordered_timings, color_depth)
    encoding_lines = [f"  SVD count: {session.current_vic_count}/{MAX_SVD_VICS}"]

    for vm in classification.vic_modes:
        vic_str = ", ".join(map(str, vm["vics"]))
        label = (
            f"{vm['timing']['hActive']}x{vm['timing']['vActive']}@"
            f"{vm['timing']['refreshRate']}Hz"
        )
        encoding_lines.append(f"  {label}  → VIC {vic_str} (SVD)")

    for dt in classification.dtd_modes:
        label = f"{dt['hActive']}x{dt['vActive']}@{dt['refreshRate']}Hz"
        encoding_lines.append(
            f"  {label}  → DTD ({dt['pixelClockKhz'] / 1000:.1f} MHz)"
        )

    for di in classification.display_id_modes:
        label = f"{di['hActive']}x{di['vActive']}@{di['refreshRate']}Hz"
        encoding_lines.append(
            f"  {label}  → DisplayID Type VII ({di['pixelClockKhz'] / 1000:.1f} MHz)"
        )

    if classification.needs_frl:
        fl = FRL_LEVELS[classification.frl_level]
        encoding_lines.append(
            f"  FRL Level {fl['level']} "
            f"({fl['lanes']}x{fl['rateGbps']} Gbps = {fl['bandwidthGbps']} Gbps)"
        )

    if classification.fallback_dtd:
        fb = classification.fallback_dtd
        encoding_lines.append(
            f"  Base block DTD: "
            f"{fb['hActive']}x{fb['vActive']}@{fb['refreshRate']}Hz (fallback)"
        )

    if encoding_lines:
        _note("\n".join(encoding_lines), "Mode encoding")

    # ---- Output filename -----------------------------------------------
    default_filename = f"{preferred['hActive']}x{preferred['vActive']}.bin"
    output_file = _handle_cancel(
        questionary.text(
            "Output filename",
            placeholder=default_filename,
            default=default_filename,
        ).ask()
    )

    # ---- Confirm -------------------------------------------------------
    confirmed = _handle_cancel(
        questionary.confirm(f"Generate EDID and write to {output_file}?").ask()
    )
    if not confirmed:
        _console.print("[red]Cancelled.[/red]")
        return EXIT_SUCCESS

    # ---- Build EDID binary ---------------------------------------------
    with _console.status(
        "[bold cyan]Building EDID binary...[/bold cyan]", spinner="dots"
    ):
        state = {
            "displayName": display_name,
            "mfgId": mfg_id,
            "iface": iface,
            "colorDepth": color_depth,
            "dpi": dpi,
            "hdr": hdr,
            "audio": audio,
        }
        edid_binary = build_edid_binary(state, ordered_timings)

    block_count = len(edid_binary) // 128
    _console.print(
        f"[green]Built {len(edid_binary)}-byte EDID ({block_count} block(s))[/green]"
    )

    # ---- Write file ----------------------------------------------------
    Path(output_file).write_bytes(edid_binary)
    _log_success(f"Wrote {output_file}")

    # ---- Validate with edid-decode -------------------------------------
    if has_edid_decode:
        with _console.status(
            "[bold cyan]Validating with edid-decode...[/bold cyan]", spinner="dots"
        ):
            try:
                result = subprocess.run(
                    ["edid-decode", "--check", output_file],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                output = result.stdout + result.stderr

                if "FAIL" in output:
                    _console.print(
                        "[yellow]Validation completed with warnings[/yellow]"
                    )
                    fail_lines = [
                        l
                        for l in output.split("\n")
                        if "FAIL" in l or "Block 0" in l or "Block 1" in l
                    ]
                    if fail_lines:
                        _log_warn("\n".join(fail_lines))
                else:
                    _console.print("[green]Validation passed[/green]")
            except Exception:
                _console.print("[yellow]Validation failed to run[/yellow]")

    # ---- Usage note ----------------------------------------------------
    usage_lines = [
        "Copy to /lib/firmware/edid/ and load with:",
        f"  drm_kms_helper.edid_firmware=edid/{output_file}",
        "",
        "Or specify per-connector:",
        f"  drm_kms_helper.edid_firmware=DP-1:edid/{output_file}",
    ]
    _note("\n".join(usage_lines), "Usage")

    _outro(f"Done! Generated {output_file}")
    return EXIT_SUCCESS


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> int:
    """CLI entry point — run the wizard and return exit code."""
    try:
        return run_wizard()
    except WizardCancel:
        _console.print("[red]Operation cancelled.[/red]")
        return EXIT_SUCCESS
    except (KeyboardInterrupt, EOFError):
        _console.print("[red]Interactive wizard requires a TTY.[/red]")
        return 1


if __name__ == "__main__":
    sys.exit(main())
