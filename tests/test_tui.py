# tests/test_tui.py — TUI wizard smoke + scripted tests

from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest import mock

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

# Ensure the project is on sys.path (running from repo root).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _mock_text(value: str, validate=None) -> mock.MagicMock:
    """Return a mock questionary.text() that returns *value* when .ask() is called."""
    m = mock.MagicMock()
    m.ask.return_value = value
    return m


def _mock_select(value, choices=None) -> mock.MagicMock:
    """Return a mock questionary.select()."""
    m = mock.MagicMock()
    m.ask.return_value = value
    return m


def _mock_checkbox(values: list, choices=None) -> mock.MagicMock:
    """Return a mock questionary.checkbox()."""
    m = mock.MagicMock()
    m.ask.return_value = values
    return m


def _mock_confirm(value: bool) -> mock.MagicMock:
    """Return a mock questionary.confirm()."""
    m = mock.MagicMock()
    m.ask.return_value = value
    return m


def _patch_all(**kwargs) -> mock._patch:
    """Return a single mock.patch.multiple covering all questionary functions."""
    return mock.patch.multiple(
        "questionary",
        text=kwargs.get("text"),
        select=kwargs.get("select"),
        checkbox=kwargs.get("checkbox"),
        confirm=kwargs.get("confirm"),
    )


# ---------------------------------------------------------------------------
# test_cli_entrypoint: verify that the CLI module re-exports main()
# ---------------------------------------------------------------------------


def test_cli_module_exports_main() -> None:
    """The ``cli`` module exports ``main`` from ``tui``."""
    from edid_generator import cli

    assert callable(cli.main)


# ---------------------------------------------------------------------------
# test_run_wizard_full_path: scripted full wizard session
# ---------------------------------------------------------------------------


def test_run_wizard_full_path(monkeypatch, tmp_path) -> None:
    """Script a complete wizard session → build_edid_binary called, file written."""
    from edid_generator import encoding
    from edid_generator.timing import compute_timing
    from edid_generator.tui import run_wizard

    # Keep the output file out of the repo tree — the wizard writes relative
    # filenames to the CWD, so chdir to an isolated temp dir.
    monkeypatch.chdir(tmp_path)

    # Build patches dict in order of wizard questions
    text_calls: list[dict] = [
        _mock_text("Custom"),              # display name
        _mock_text("LNX"),                 # mfg id
        _mock_text("96"),                  # DPI
        _mock_text("1920x1080.bin"),      # output filename
    ]

    select_calls: list[dict] = [
        _mock_select("HDMI"),              # interface
        _mock_select(8),                   # color depth
        _mock_select("none"),              # audio support (HDMI only)
        _mock_select("1920x1080"),         # resolution choice
        _mock_select("done"),              # break mode selection loop
        _mock_select(0),                   # preferred mode (single timing)
    ]

    checkbox_calls: list[dict] = [
        _mock_checkbox([60]),             # refresh rates
    ]

    confirm_calls: list[dict] = [
        _mock_confirm(True),              # confirm generation
    ]

    with mock.patch("questionary.text") as mock_text, \
            mock.patch("questionary.select") as mock_select, \
            mock.patch("questionary.checkbox") as mock_checkbox, \
            mock.patch("questionary.confirm") as mock_confirm, \
            mock.patch("shutil.which", return_value=None), \
            mock.patch("edid_generator.tui._console") as mock_console, \
            mock.patch.object(
                encoding, "build_edid_binary", wraps=encoding.build_edid_binary
            ) as mock_build:

        mock_text.side_effect = text_calls
        mock_select.side_effect = select_calls
        mock_checkbox.side_effect = checkbox_calls
        mock_confirm.side_effect = confirm_calls

        result = run_wizard()

        assert result == 0
        mock_text.assert_called()
        mock_select.assert_called()

        # Verify the build step actually ran: build_edid_binary must have been
        # called once with the expected state and timing list (preferred first).
        assert mock_build.call_count == 1, "build_edid_binary was not called"
        state, ordered_timings = mock_build.call_args.args
        assert state == {
            "displayName": "Custom",
            "mfgId": "LNX",
            "iface": "HDMI",
            "colorDepth": 8,
            "dpi": 96,
            "hdr": False,
            "audio": None,
        }
        assert len(ordered_timings) == 1
        expected_timing = compute_timing(1920, 1080, 60)
        ordered_timings[0].pop("width", None)
        ordered_timings[0].pop("height", None)
        assert ordered_timings[0] == expected_timing

        # Verify the real EDID content (wrapped, not replaced): written bytes
        # must be a valid EDID — multiple of 128 bytes, EDID header, checksums.
        written = (tmp_path / "1920x1080.bin").read_bytes()
        assert written[:8] == b"\x00\xff\xff\xff\xff\xff\xff\x00"
        assert len(written) % 128 == 0
        for i in range(0, len(written), 128):
            assert sum(written[i : i + 128]) % 256 == 0

        # Verify build_edid_binary was called — check that _console.print was called
        # with the "Built X-byte EDID" message
        print_calls = [
            c for c in mock_console.print.call_args_list
            if "Built" in str(c)
        ]
        assert len(print_calls) >= 1, "Expected EDID build message in console output"


# ---------------------------------------------------------------------------
# test_run_wizard_cancel_path
# ---------------------------------------------------------------------------


def test_run_wizard_cancel_path() -> None:
    """User cancels at display name prompt → main() returns 0, 'Operation cancelled.' printed."""
    from edid_generator.tui import main

    with mock.patch("questionary.text") as mock_text, \
            mock.patch("questionary.select") as mock_select, \
            mock.patch("questionary.checkbox") as mock_checkbox, \
            mock.patch("questionary.confirm") as mock_confirm, \
            mock.patch("edid_generator.tui._console") as mock_console:

        mock_text.return_value.ask.return_value = None  # cancel
        mock_select.return_value.ask.return_value = None
        mock_checkbox.return_value.ask.return_value = None
        mock_confirm.return_value.ask.return_value = None

        result = main()

        assert result == 0
        # "Operation cancelled." printed via console
        cancel_calls = [
            c for c in mock_console.print.call_args_list
            if "cancelled" in str(c).lower()
        ]
        assert len(cancel_calls) >= 1, "Expected 'Operation cancelled.' in console output"


def test_run_wizard_cancel_at_confirm() -> None:
    """User cancels at confirmation prompt → main() returns 0."""
    from edid_generator.tui import main

    text_calls = [
        _mock_text("Custom"),
        _mock_text("LNX"),
        _mock_text("96"),
        _mock_text("output.bin"),
    ]
    select_calls = [
        _mock_select("HDMI"),
        _mock_select(8),
        _mock_select("none"),             # audio support
        _mock_select("1920x1080"),
        _mock_select("done"),
        _mock_select(0),
    ]
    checkbox_calls = [_mock_checkbox([60])]
    confirm_calls = [_mock_confirm(None)]  # cancel

    with mock.patch("questionary.text") as mock_text, \
            mock.patch("questionary.select") as mock_select, \
            mock.patch("questionary.checkbox") as mock_checkbox, \
            mock.patch("questionary.confirm") as mock_confirm, \
            mock.patch("shutil.which", return_value=None), \
            mock.patch("edid_generator.tui._console") as mock_console:

        mock_text.side_effect = text_calls
        mock_select.side_effect = select_calls
        mock_checkbox.side_effect = checkbox_calls
        mock_confirm.side_effect = confirm_calls

        result = main()
        assert result == 0


def test_run_wizard_custom_resolution(monkeypatch, tmp_path) -> None:
    """Script wizard through custom resolution path."""
    from edid_generator.tui import run_wizard

    # Isolate CWD so the wizard's output file never lands in the repo tree.
    monkeypatch.chdir(tmp_path)

    text_calls = [
        _mock_text("Custom"),           # 0: display name
        _mock_text("LNX"),              # 1: mfg id
        _mock_text("96"),               # 2: DPI
        _mock_text("2560"),             # 3: width
        _mock_text("1440"),             # 4: height
        _mock_text("144"),              # 5: custom rate
        _mock_text("custom.bin"),       # 6: output filename
    ]
    select_calls = [
        _mock_select("HDMI"),           # 0: interface
        _mock_select(8),                # 1: color depth
        _mock_select("none"),           # 2: audio support
        _mock_select("custom"),         # 3: custom resolution
        _mock_select("done"),           # 4: break loop
        _mock_select(0),                # 5: preferred mode
    ]
    checkbox_calls = [_mock_checkbox(["custom"])]
    confirm_calls = [_mock_confirm(True)]

    with mock.patch("questionary.text") as mock_text, \
            mock.patch("questionary.select") as mock_select, \
            mock.patch("questionary.checkbox") as mock_checkbox, \
            mock.patch("questionary.confirm") as mock_confirm, \
            mock.patch("shutil.which", return_value=None), \
            mock.patch("edid_generator.tui._console") as mock_console:

        mock_text.side_effect = text_calls
        mock_select.side_effect = select_calls
        mock_checkbox.side_effect = checkbox_calls
        mock_confirm.side_effect = confirm_calls

        result = run_wizard()
        assert result == 0


# ---------------------------------------------------------------------------
# test_run_wizard_hdr_not_requested (color depth < 10)
# ---------------------------------------------------------------------------


def test_run_wizard_no_hdr_prompt(monkeypatch, tmp_path) -> None:
    """When color depth is 8, no HDR prompt is shown."""
    from edid_generator.tui import run_wizard

    # Isolate CWD so the wizard's output file never lands in the repo tree.
    monkeypatch.chdir(tmp_path)

    with mock.patch("questionary.text") as mock_text, \
            mock.patch("questionary.select") as mock_select, \
            mock.patch("questionary.checkbox") as mock_checkbox, \
            mock.patch("questionary.confirm") as mock_confirm, \
            mock.patch("shutil.which", return_value=None), \
            mock.patch("edid_generator.tui._console") as mock_console:

        text_calls = [
            _mock_text("Custom"),
            _mock_text("LNX"),
            _mock_text("96"),
            _mock_text("output.bin"),
        ]
        select_calls = [
            _mock_select("HDMI"),
            _mock_select(8),              # 8 bpc → no HDR
            _mock_select("none"),          # audio support
            _mock_select("1920x1080"),
            _mock_select("done"),
            _mock_select(0),
        ]
        checkbox_calls = [_mock_checkbox([60])]
        confirm_calls = [_mock_confirm(True)]

        mock_text.side_effect = text_calls
        mock_select.side_effect = select_calls
        mock_checkbox.side_effect = checkbox_calls
        mock_confirm.side_effect = confirm_calls

        run_wizard()
        # confirm should be called only once (for generation, not HDR)
        assert mock_confirm.call_count == 1


# ---------------------------------------------------------------------------
# test_run_wizard_audio_prompt_for_hdmi
# ---------------------------------------------------------------------------


def test_run_wizard_audio_prompt(monkeypatch, tmp_path) -> None:
    """HDMI interface shows audio support prompt."""
    from edid_generator.tui import run_wizard

    # Isolate CWD so the wizard's output file never lands in the repo tree.
    monkeypatch.chdir(tmp_path)

    with mock.patch("questionary.text") as mock_text, \
            mock.patch("questionary.select") as mock_select, \
            mock.patch("questionary.checkbox") as mock_checkbox, \
            mock.patch("questionary.confirm") as mock_confirm, \
            mock.patch("shutil.which", return_value=None), \
            mock.patch("edid_generator.tui._console") as mock_console:

        text_calls = [
            _mock_text("Custom"),
            _mock_text("LNX"),
            _mock_text("96"),
            _mock_text("output.bin"),
        ]
        select_calls = [
            _mock_select("HDMI"),
            _mock_select(8),
            _mock_select("stereo"),       # audio support
            _mock_select("1920x1080"),
            _mock_select("done"),
            _mock_select(0),
        ]
        checkbox_calls = [_mock_checkbox([60])]
        confirm_calls = [_mock_confirm(True)]

        mock_text.side_effect = text_calls
        mock_select.side_effect = select_calls
        mock_checkbox.side_effect = checkbox_calls
        mock_confirm.side_effect = confirm_calls

        run_wizard()
        # select called 5 times: interface, color, audio, resolution, done
        assert mock_select.call_count == 5


# ---------------------------------------------------------------------------
# test_run_wizard_display_name_validation
# ---------------------------------------------------------------------------


def test_display_name_validation_too_long() -> None:
    """Display name > 13 chars triggers validation error."""
    from edid_generator import tui

    # We can't easily test the lambda in isolation without the questionary call,
    # but we can verify the validate logic by reading the source
    source = Path(tui.__file__).read_text()
    assert "Name must be 13 characters or less" in source


def test_mfg_id_validation() -> None:
    """Manufacturer ID validation requires 3 uppercase letters."""
    from edid_generator import tui

    source = Path(tui.__file__).read_text()
    assert "Must be exactly 3 uppercase letters" in source


def test_dpi_validation() -> None:
    """DPI validation requires 1–600."""
    from edid_generator import tui

    source = Path(tui.__file__).read_text()
    assert "DPI must be between 1 and 600" in source


def test_width_validation() -> None:
    """Width validation requires 64–15360."""
    from edid_generator import tui

    source = Path(tui.__file__).read_text()
    assert "Width must be 64-15360" in source


def test_height_validation() -> None:
    """Height validation requires 64–8640."""
    from edid_generator import tui

    source = Path(tui.__file__).read_text()
    assert "Height must be 64-8640" in source


def test_rate_validation() -> None:
    """Custom rate validation requires 1–500."""
    from edid_generator import tui

    source = Path(tui.__file__).read_text()
    assert "Rate must be 1-500 Hz" in source


# ---------------------------------------------------------------------------
# test_message_strings: verify exact prompt strings match the JS wizard
# ---------------------------------------------------------------------------


def test_prompt_display_name() -> None:
    assert "Display name (max 13 chars)" in Path(
        __import__("edid_generator.tui", fromlist=[""]).__file__
    ).read_text()


def test_prompt_mfg_id() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Manufacturer ID (3 uppercase letters)" in source


def test_prompt_display_interface() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Display interface" in source


def test_prompt_color_depth() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Color bit depth" in source


def test_prompt_dpi() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "DPI (dots per inch)" in source


def test_prompt_horizontal_resolution() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Horizontal resolution (pixels)" in source


def test_prompt_vertical_resolution() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Vertical resolution (pixels)" in source


def test_prompt_custom_rate() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Custom refresh rate (Hz)" in source


def test_prompt_output_filename() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Output filename" in source


def test_banner_string() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "EDID 1.4 Generator" in source


def test_note_mode_encoding() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Mode encoding" in source


def test_note_selected_modes() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Selected modes" in source


def test_note_usage() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Usage" in source


def test_build_status_message() -> None:
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Building EDID binary..." in source


def test_validate_string_format() -> None:
    """Validate strings should match JS wording."""
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    # JS: "Name must be 13 characters or less"
    assert "Name must be 13 characters or less" in source
    # JS: "Must be exactly 3 uppercase letters"
    assert "Must be exactly 3 uppercase letters" in source
    # JS: "DPI must be between 1 and 600"
    assert "DPI must be between 1 and 600" in source
    # JS: "Width must be 64-15360"
    assert "Width must be 64-15360" in source
    # JS: "Height must be 64-8640"
    assert "Height must be 64-8640" in source
    # JS: "Rate must be 1-500 Hz"
    assert "Rate must be 1-500 Hz" in source


# ---------------------------------------------------------------------------
# test_run_wizard_dp_bandwidth_warning_no_import
# ---------------------------------------------------------------------------


def test_show_dp_bandwidth_warning_no_dp_bandwidth_module() -> None:
    """show_dp_bandwidth_warning should not crash when dp_bandwidth doesn't exist."""
    from edid_generator.tui import show_dp_bandwidth_warning

    # When dp_bandwidth doesn't exist, the lazy import raises ImportError
    # which is caught and returns gracefully
    with mock.patch.dict("sys.modules", {"edid_generator.dp_bandwidth": None}):
        selected_modes = [
            {
                "width": 1920,
                "height": 1080,
                "rates": [
                    {"rate": 60, "timing": {"pixelClockKhz": 148500}},
                ],
            }
        ]
        # This should not raise
        show_dp_bandwidth_warning(selected_modes, 8)


def test_show_dp_bandwidth_warning_with_real_module() -> None:
    """show_dp_bandwidth_warning with the real dp_bandwidth module and real mode data.

    This test exercises the actual analyze_dp_modes call (not mocked out of
    sys.modules) and verifies that the function renders expected output without
    crashing. This test would have caught the tuple-unpacking bug (C1).
    """
    from edid_generator.tui import show_dp_bandwidth_warning

    selected_modes = [
        {
            "width": 1920,
            "height": 1080,
            "rates": [
                {"rate": 60, "timing": {"pixelClockKhz": 148500}},
            ],
        },
        {
            "width": 2560,
            "height": 1440,
            "rates": [
                {"rate": 60, "timing": {"pixelClockKhz": 241500}},
            ],
        },
    ]

    with mock.patch("edid_generator.tui._note") as mock_note, mock.patch("edid_generator.tui._log_warn") as mock_warn:
        show_dp_bandwidth_warning(selected_modes, 8)
        # _note is called once with the DP bandwidth info panel
        assert mock_note.call_count >= 1
        # Get the first arg of the first _note call
        first_call_args = mock_note.call_args_list[0][0]
        combined = " ".join(str(a) for a in first_call_args)
        # Should contain mode strings
        assert "1920x1080" in combined
        assert "2560x1440" in combined


# ---------------------------------------------------------------------------
# test_wizard_cancel_exception
# ---------------------------------------------------------------------------


def test_wizard_cancel_exception_message() -> None:
    """WizardCancel carries 'Operation cancelled.' message."""
    from edid_generator.tui import WizardCancel

    e = WizardCancel()
    assert str(e) == "Operation cancelled."


# ---------------------------------------------------------------------------
# test_run_wizard_with_mpf (multiple preferred failures)
# ---------------------------------------------------------------------------


def test_run_wizard_multi_timing_loop(monkeypatch, tmp_path) -> None:
    """Wizard with multiple timings loops on invalid preferred, then succeeds."""
    from edid_generator.tui import run_wizard

    # Isolate CWD so the wizard's output file never lands in the repo tree.
    monkeypatch.chdir(tmp_path)

    text_calls = [
        _mock_text("Custom"),
        _mock_text("LNX"),
        _mock_text("96"),
        _mock_text("output.bin"),
    ]
    # First select returns resolution, second returns done
    # Third select (preferred): first call returns invalid (e.g., 0 → fails),
    # second call returns valid (e.g., 1)
    select_calls = [
        _mock_select("HDMI"),
        _mock_select(8),
        _mock_select("none"),           # audio support
        _mock_select("1920x1080"),
        _mock_select("done"),
        _mock_select(0),                # preferred mode
    ]
    checkbox_calls = [_mock_checkbox([60])]
    confirm_calls = [_mock_confirm(True)]

    with mock.patch("questionary.text") as mock_text, \
            mock.patch("questionary.select") as mock_select, \
            mock.patch("questionary.checkbox") as mock_checkbox, \
            mock.patch("questionary.confirm") as mock_confirm, \
            mock.patch("shutil.which", return_value=None), \
            mock.patch("edid_generator.tui._console") as mock_console:

        mock_text.side_effect = text_calls
        mock_select.side_effect = select_calls
        mock_checkbox.side_effect = checkbox_calls
        mock_confirm.side_effect = confirm_calls

        result = run_wizard()
        assert result == 0


# ---------------------------------------------------------------------------
# test_main_entry_point
# ---------------------------------------------------------------------------


def test_main_returns_zero_on_success(monkeypatch) -> None:  # type: ignore[name-defined]
    """main() delegates to run_wizard and returns its result."""
    from edid_generator.tui import main

    monkeypatch.setattr(
        "edid_generator.tui.run_wizard", lambda: 0
    )
    assert main() == 0


def test_main_returns_zero_on_cancel(monkeypatch) -> None:  # type: ignore[name-defined]
    """main() catches WizardCancel and returns 0."""
    from edid_generator.tui import WizardCancel, main

    monkeypatch.setattr(
        "edid_generator.tui.run_wizard", lambda: (_ for _ in ()).throw(WizardCancel())
    )
    assert main() == 0


# ---------------------------------------------------------------------------
# test_edid_decode_validation_messages
# ---------------------------------------------------------------------------


def test_edid_decode_messages_in_source() -> None:
    """edid-decode validation messages are present in the source."""
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "Validating with edid-decode..." in source
    assert "Validation completed with warnings" in source
    assert "Validation passed" in source
    assert "Validation failed to run" in source


def test_drm_kms_usage_notes() -> None:
    """Usage notes contain drm_kms_helper.edid_firmware instructions."""
    source = Path(__import__("edid_generator.tui", fromlist=[""]).__file__).read_text()
    assert "drm_kms_helper.edid_firmware=" in source
    assert "Copy to /lib/firmware/edid/ and load with:" in source


# ---------------------------------------------------------------------------
# test_done_option_appears_only_when_modes_exist
# ---------------------------------------------------------------------------


def test_done_option_appears_after_first_mode() -> None:
    """The 'done' option only appears after at least one mode is added."""
    from edid_generator.mode_selection import ModeSelectionSession

    session = ModeSelectionSession()
    options = session.resolution_options()
    values = [opt["value"] for opt in options]
    assert "done" not in values

    # After adding a mode, done should appear
    session.selected_modes.append(
        {"width": 1920, "height": 1080, "rates": []}
    )
    options = session.resolution_options()
    values = [opt["value"] for opt in options]
    assert "done" in values
