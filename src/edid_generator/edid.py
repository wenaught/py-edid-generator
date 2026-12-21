"""Domain value objects for EDID — EdidVersion, ColorDepth, DisplayInterface.

Frozen dataclasses encoding EDID metadata (version, color depth, display
interface) with delegate encoding to constants.COLOR_DEPTH_BITS and
constants.INTERFACE_BITS.
"""

from __future__ import annotations

from dataclasses import dataclass

from .constants import COLOR_DEPTH_BITS, INTERFACE_BITS


# ---------------------------------------------------------------------------
# EdidVersion
# ---------------------------------------------------------------------------

@dataclass(frozen=True, order=True)
class EdidVersion:
    """EDID minor version — `1.x`."""

    minor: int

    @property
    def name(self) -> str:
        """Return the human-readable version string, e.g. ``'1.3'``."""
        return f"1.{self.minor}"

    @classmethod
    def from_interface(cls, iface: str) -> EdidVersion:
        """Derive the EDID version associated with *iface*.

        HDMI → ``1.3``, DisplayPort → ``1.4``.
        Raises ``ValueError`` for any other interface name.
        """
        _IFACE_MINOR = {
            "HDMI": 3,
            "DisplayPort": 4,
        }
        if iface not in _IFACE_MINOR:
            raise ValueError(
                f"Unknown interface {iface!r}; "
                f"expected one of {list(_IFACE_MINOR)}"
            )
        return cls(minor=_IFACE_MINOR[iface])


# ---------------------------------------------------------------------------
# ColorDepth
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ColorDepth:
    """Bits-per-channel colour depth (6, 8, 10, or 12)."""

    bpc: int

    @classmethod
    def from_bpc(cls, bpc: int) -> ColorDepth:
        """Create a ``ColorDepth`` from *bpc* (6/8/10/12).

        Raises ``ValueError`` for any other value.
        """
        if bpc not in COLOR_DEPTH_BITS:
            raise ValueError(
                f"Invalid color depth {bpc!r}; "
                f"expected one of {list(COLOR_DEPTH_BITS)}"
            )
        return cls(bpc=bpc)

    def encode_video_input_bits(self) -> int:
        """Return the 3-bit EDID video-input field for this colour depth."""
        return COLOR_DEPTH_BITS[self.bpc]


# ---------------------------------------------------------------------------
# DisplayInterface
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DisplayInterface:
    """Physical display interface type."""

    name: str

    def __post_init__(self) -> None:
        if self.name not in INTERFACE_BITS:
            raise ValueError(
                f"Unknown interface {self.name!r}; "
                f"expected one of {list(INTERFACE_BITS)}"
            )

    def encode_video_input_bits(self) -> int:
        """Return the 4-bit EDID video-input field for this interface."""
        return INTERFACE_BITS[self.name]

    def edid_version(self, edid_version: EdidVersion | None = None) -> EdidVersion:
        """Return the EDID version for this interface.

        When *edid_version* is ``None``, derive the default from
        ``self.name`` via :meth:`EdidVersion.from_interface`.
        When a version is passed, return it unchanged.
        """
        if edid_version is None:
            return EdidVersion.from_interface(self.name)
        return edid_version
