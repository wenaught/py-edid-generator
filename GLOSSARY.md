# Glossary

Terms and concepts as used in this codebase.

## mode-selection

The `ModeSelectionSession` flow in `mode_selection.py`. A stateful session object that guides the user (or a caller) through selecting display modes. Each mode is added with `add_mode(width, height, rates)` — it computes a timing per rate (pixel clock in `pixelClockKhz`, kHz), tracks the VIC set (`added_vic_set`) and SVD count (`current_vic_count`, capped at `MAX_SVD_VICS`), and rolls back on SVD overflow, returning an `AddModeResult` (`ok`, `reason`, `timings`, `new_vics`). Session state lives in `selected_modes` (a list of `{"width", "height", "rates": [{"rate", "timing"}]}`) and `all_timings` (a flat list of timing dicts). `choose_preferred(preferred_idx)` validates the preferred mode — rejecting pixel clocks above the 655.35 MHz DTD limit with no fallback — and returns a `PrefResult`; `ordered_timings(preferred_idx)` yields the preferred-first ordering for the encoder, `summary_lines()` renders the selection summary, `encoding_summary(classification, current_vic_count)` renders the encoding strategy, and `default_filename(timing)` suggests the output name. The picker builders `resolution_options()` and `rate_options(width, height)` feed the TUI.

## EdidVersion

A value object (defined in `edid.py`) representing the EDID minor version — the major version is implicitly 1. Construct it directly as `EdidVersion(minor=3)` or derive it from the interface: `EdidVersion.from_interface("HDMI")` → 1.3 and `EdidVersion.from_interface("DisplayPort")` → 1.4. The `.minor` int field (with the `.name` property returning `"1.3"`/`"1.4"`) drives version-sensitive behavior: byte-20 video-input flags (EDID 1.4+), block-map insertion (EDID 1.3 only), and the range-limits descriptor.

## extension-planner

The `plan_extensions` function in `planning.py`. Given a classified EDID configuration (list of modes, HDR/FRL flags, interface type), it decides how many CTA-861 and DisplayID blocks are needed, allocates SVDs, DTDs, and data blocks to slots, and returns an `ExtensionPlan` describing the per-block content. It is the bridge between classification/mode-selection and the per-block encoders.

## TUI adapter

The `tui.py` module. It wraps the `ModeSelectionSession` core with a `questionary` + `rich` interactive interface, handling user input, validation, and display formatting. The wizard drives the session through `resolution_options()` and `rate_options(width, height)` pickers, `add_mode(width, height, rates)` for each selected mode (reporting the per-rate VIC/DTD/DisplayID encoding), `summary_lines()` for the selection panel, and `choose_preferred(preferred_idx)` in the preferred-mode validation loop — with the default-preferred index and preferred-first reordering computed inline in the TUI. Finally it calls `build_edid_binary(state, ordered_timings)` to assemble the EDID, writes the file, and optionally validates it with `edid-decode`. It also presents the DP bandwidth warning for DisplayPort sessions.

## VIC

Video Identification Code — a CTA-861 standardized numeric code that uniquely identifies a video mode (resolution, refresh rate, aspect ratio, interlacing). VIC 16 = 1920x1080@60Hz 16:9 progressive, for example. VICs are emitted as SVDs in the CTA-861 extension. Not all modes have a VIC — custom or non-standard modes get a DTD instead.

## SVD

Short Video Descriptor — a 3-byte CTA-861 data block encoding a VIC (bytes 1–2) and a flag (byte 3) indicating whether the mode supports underscan. Up to 31 SVDs can be declared in a CTA-861 extension block.

## DTD

Detailed Timing Descriptor — an 18-byte block describing a video mode's pixel clock, active area, blanking intervals, sync polarity, and margins. DTDs are used for modes without a VIC (custom resolutions, non-standard timings). The base block holds one DTD (the preferred mode); CTA-861 blocks hold additional DTDs.

## CEA / CTA-861

CTA-861 (Consumer Electronics Association) is the standard defining CEA extension blocks for HDMI and modern displays. This codebase implements CTA-861D-era features: SVDs, HDMI VSDB, audio blocks, speaker allocation, VCDB, colorimetry blocks, HDR static metadata, VFPDB/NVRDB, and cascaded DTDs.

## DisplayID

DisplayID 2.0 extension blocks (tag 0x70) for ultra-high-bandwidth modes whose pixel clock exceeds 655.35 MHz (the DTD limit). The generator produces DisplayID blocks containing a Display Parameters Data Block and Type VII Detailed Timings (supporting pixel clocks up to 16+ GHz with 1 kHz resolution).

## FRL

Fixed Rate Link — an HDMI 2.1 feature that reserves a fixed bandwidth for video data. Declared in the HDMI Forum Vendor Specific Data Block. The `constants.py` module defines FRL levels (e.g., level 1 = 9 Gbps, up to level 6 = 48 Gbps) and the classification module sets the FRL flag when the configuration requires HDMI 2.1 bandwidth.

## block map

A 128-byte extension block (tag 0xF0) present in EDID 1.3 when there are multiple extension blocks. It declares the types of all extensions present in the EDID. This codebase inserts a block map when the EDID version is 1.3 and more than one data extension (CTA-861, DisplayID) is needed.

## CVT-RB

CVT Reduced Blanking v1 — a VESA standard for calculating timing parameters. Instead of specifying full blanking intervals, the user provides resolution, refresh rate, and optionally a blanking percentage; the algorithm computes pixel clock, front/back porch, and sync widths. This is the default timing calculation mode for non-standard resolutions in this codebase.

## HDMI VSDB / HF-VSDB

HDMI Vendor Specific Data Block (VSDB, tag 0x0C) and HDMI Forum VSDB (HF-VSDB, tag 0x10). The VSDB declares Deep Color support (8/10/12/16 bit), maximum TMDS clock, and YCbCr 4:4/4:2 support. The HF-VSDB (introduced in HDMI 2.1) adds FRL capability levels, DSC support, and ALLM flag.

## VCDB

Video Capability Data Block (tag 0x0E) — declares whether the display supports underscan and whether basic audio is supported on the HDMI link.

## Colorimetry / HDR static metadata

Colorimetry Data Block (tag 0x0B) declares supported color spaces (sRGB, BT.601, BT.709, BT.2020). HDR Static Metadata (tag 0x10) declares EOTFs (SDR transfer, ST2084/PQ, HLG), maximum and minimum display luminance values, and static metadata flag — all emitted when HDR is enabled (color depth >= 10 bpc).

## VFPDB / NVRDB

Video Format Parameters Data Block (VFPDB, tag 0x0F) and Native Resolution Data Block (NVRDB, tag 0x11). Used for 4K and higher resolutions. VFPDB declares the preferred video format (resolution, refresh rate, aspect ratio, scan type). NVRDB declares the physical native resolution of the display.

## DP link rate / lanes

DisplayPort link parameters: the link rate per lane (1.62, 2.7, 5.4, 8.1 Gbps — corresponding to RBR, HBR, HBR2, HBR3) and the number of lanes (1, 2, or 4). The total bandwidth is `link_rate × lanes × 8/10` (for 8b/10b encoding). The `dp_bandwidth.py` module computes available bandwidth and filters EDID modes that exceed it.

## range limits descriptor

An 18-byte descriptor (slot 1 in the base block) that declares the horizontal frequency range (kHz), vertical frequency range (Hz), and maximum pixel clock (MHz). Computed by `timing.encode_range_limits` based on the selected modes and interface type.

## preferred (native) mode

The primary display mode — the resolution and refresh rate the display is designed for. It is the mode that appears as the preferred DTD in the base block descriptor slot and is listed first in the CTA-861 SVD list. The user selects it during the TUI wizard's preferred mode step.
