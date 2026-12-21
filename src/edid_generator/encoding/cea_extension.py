"""CEA-861 extension block emitter — port of JS ``cea-extension.mjs``.

Implements CEA extension block building with all data blocks:
SVD, HDMI VSDB, HF-VSDB, Audio, Speaker Allocation, VCDB, Colorimetry,
HDR Static Metadata, VFPDB, NVRDB, and DTDs.

Byte-for-byte parity with the JS ``buildCeaExtensionBlock`` and
``computeDataBlockSize`` (lib/cea-extension.mjs).
"""

from __future__ import annotations

from ..classification import Classification
from ..constants import VIC_TABLE
from ..timing import compute_checksum, encode_detailed_timing


# ---------------------------------------------------------------------------
# needs_vfpdb_nvrdb  — JS L4–8
# ---------------------------------------------------------------------------


def needs_vfpdb_nvrdb(classification):
    """Return ``True`` if the preferred VIC has width or height ≥ 4096.

    This guards writing VFPDB and NVRDB data blocks per CTA-861-D.
    """
    if not classification or not classification.preferred_vic:
        return False
    info = VIC_TABLE.get(classification.preferred_vic)
    return info is not None and (info["width"] >= 4096 or info["height"] >= 4096)


# ---------------------------------------------------------------------------
# _write_ext_tag_data  — Candidate-4 consolidation
# ---------------------------------------------------------------------------


def _write_ext_tag_data(buf, offset, tag_code, payload):
    """Write an extended-tag data block with a 2-byte payload.

    Consolidates the identical VFPDB/NVRDB 3-line shape into one helper.

    Parameters
    ----------
    buf:
        Bytearray (128 bytes).
    offset:
        Current write position.
    tag_code:
        Extended tag code (e.g. 0x0D for VFPDB, 0x08 for NVRDB).
    payload:
        Single payload byte (e.g. preferred VIC).

    Returns
    -------
    int
        3 (always).
    """
    buf[offset] = (7 << 5) | 2  # 0xE2: extended tag, length 2
    buf[offset + 1] = tag_code
    buf[offset + 2] = payload
    return 3


# ---------------------------------------------------------------------------
# write_svd_block  — JS L15–22
# ---------------------------------------------------------------------------


def write_svd_block(buf, offset, vic_list):
    """Write SVD (Short Video Descriptor) block.

    Tag 2 (Video), one byte header + one byte per VIC.

    Parameters
    ----------
    buf:
        Bytearray (128 bytes).
    offset:
        Current write position.
    vic_list:
        List of VIC numbers.

    Returns
    -------
    int
        ``1 + len(vic_list)``.
    """
    length = len(vic_list)
    buf[offset] = (2 << 5) | length  # Tag 2 (Video), length = number of VICs
    for i in range(length):
        buf[offset + 1 + i] = vic_list[i] & 0xFF
    return 1 + length


# ---------------------------------------------------------------------------
# write_hdmi_vsdb  — JS L28–46
# ---------------------------------------------------------------------------


def write_hdmi_vsdb(buf, offset, state, hdmi_params):
    """Write HDMI Vendor Specific Data Block (8 bytes).

    IEEE OUI 0x000C03 (HDMI Licensing), CEC phys addr 1.0.0.0.

    Parameters
    ----------
    buf:
        Bytearray (128 bytes).
    offset:
        Current write position.
    state:
        Generator state dict (must have ``colorDepth``).
    hdmi_params:
        Dict with ``maxTmdsMhz``.

    Returns
    -------
    int
        8.
    """
    buf[offset] = 0x67  # Tag 3 (VSDB), length 7
    buf[offset + 1] = 0x03  # IEEE OUI LSB
    buf[offset + 2] = 0x0C  # IEEE OUI middle
    buf[offset + 3] = 0x00  # IEEE OUI MSB
    buf[offset + 4] = 0x10  # CEC phys addr 1.0.0.0
    buf[offset + 5] = 0x00

    # Deep color flags
    dc_flags = 0
    if state["colorDepth"] >= 10:
        dc_flags |= 0x10  # DC_30bit
    if state["colorDepth"] >= 12:
        dc_flags |= 0x20  # DC_36bit
    if dc_flags:
        dc_flags |= 0x08  # DC_Y444
    buf[offset + 6] = dc_flags

    # Max TMDS clock / 5, capped at 340 MHz (value 68)
    buf[offset + 7] = min(int(hdmi_params["maxTmdsMhz"] / 5), 68)
    return 8


# ---------------------------------------------------------------------------
# write_hf_vsdb  — JS L65–115
# ---------------------------------------------------------------------------


def write_hf_vsdb(buf, offset, state, hdmi_params, classification):
    """Write HDMI Forum Vendor Specific Data Block.

    IEEE OUI 0xC45DD8 (HDMI Forum).

    Without FRL: 8 bytes (payload 7)
    With FRL: 12 bytes (payload 11) — adds FRL rate, ALLM, VRR placeholders,
    DSC flag.

    Parameters
    ----------
    buf:
        Bytearray (128 bytes).
    offset:
        Current write position.
    state:
        Generator state dict (must have ``colorDepth``).
    hdmi_params:
        Dict with ``maxTmdsMhz``.
    classification:
        ``Classification`` object.

    Returns
    -------
    int
        ``1 + payload_len``.
    """
    needs_frl = classification is not None and classification.needs_frl
    payload_len = 12 if needs_frl else 7

    buf[offset] = (3 << 5) | payload_len  # Tag 3 (VSDB), length
    buf[offset + 1] = 0xD8  # IEEE OUI LSB
    buf[offset + 2] = 0x5D  # IEEE OUI middle
    buf[offset + 3] = 0xC4  # IEEE OUI MSB
    buf[offset + 4] = 0x01  # Version 1

    # x[1]: Max TMDS char rate / 5 (0 if ≤340 MHz, capped at 600 MHz = value 120)
    above_340 = hdmi_params["maxTmdsMhz"] > 340
    buf[offset + 5] = (
        min(int(hdmi_params["maxTmdsMhz"] / 5), 120) if above_340 else 0
    )

    # x[2]: SCDC_Present + RR_Capable when >340 MHz
    buf[offset + 6] = 0xC0 if above_340 else 0x00

    # Deep color 4:2:0 flags
    dc_420 = 0
    if state["colorDepth"] >= 10:
        dc_420 |= 0x01  # DC_30bit_420
    if state["colorDepth"] >= 12:
        dc_420 |= 0x02  # DC_36bit_420

    if needs_frl:
        frl_level = classification.frl_level
        # x[3]: bits[7:4] = Max_FRL_Rate, bits[2:0] = dc420
        buf[offset + 7] = ((frl_level & 0x0F) << 4) | (dc_420 & 0x07)

        # x[4]: bit1 = ALLM
        buf[offset + 8] = 0x02  # ALLM only

        # x[5]: VRR_min[5:0] + VRR_max_upper[7:6] — 0 = no VRR
        buf[offset + 9] = 0x00

        # x[6]: VRR_max_lower — 0 = no VRR
        buf[offset + 10] = 0x00

        # x[7]: DSC capabilities
        dsc_flags = 0x80  # DSC_1p2
        if state["colorDepth"] >= 10:
            dsc_flags |= 0x01  # DSC_10bpc
        if state["colorDepth"] >= 12:
            dsc_flags |= 0x02  # DSC_12bpc
        buf[offset + 11] = dsc_flags

        # x[8]: DSC_Max_FRL_Rate + DSC_Max_Slices — 0 = default
        buf[offset + 12] = 0x00
    else:
        # x[3]: no FRL, just dc420
        buf[offset + 7] = dc_420

    return 1 + payload_len


# ---------------------------------------------------------------------------
# write_audio_block  — JS L121–127
# ---------------------------------------------------------------------------


def write_audio_block(buf, offset, audio_config):
    """Write Short Audio Descriptor data block (4 bytes).

    Format: LPCM, sample rates 32+44.1+48 kHz, bit depths 16+20+24.

    Parameters
    ----------
    buf:
        Bytearray (128 bytes).
    offset:
        Current write position.
    audio_config:
        Dict with ``sadByte1``.

    Returns
    -------
    int
        4.
    """
    buf[offset] = 0x23  # Tag 1 (Audio), length 3
    buf[offset + 1] = audio_config["sadByte1"]  # LPCM + channel count
    buf[offset + 2] = 0x07  # 32 + 44.1 + 48 kHz
    buf[offset + 3] = 0x07  # 16 + 20 + 24 bit
    return 4


# ---------------------------------------------------------------------------
# write_speaker_alloc  — JS L132–138
# ---------------------------------------------------------------------------


def write_speaker_alloc(buf, offset, audio_config):
    """Write Speaker Allocation Data Block (4 bytes).

    Parameters
    ----------
    buf:
        Bytearray (128 bytes).
    offset:
        Current write position.
    audio_config:
        Dict with ``speakerAlloc`` and ``speakerAlloc2``.

    Returns
    -------
    int
        4.
    """
    buf[offset] = 0x83  # Tag 4 (Speaker), length 3
    buf[offset + 1] = audio_config["speakerAlloc"]
    buf[offset + 2] = audio_config.get("speakerAlloc2") or 0x00
    buf[offset + 3] = 0x00
    return 4


# ---------------------------------------------------------------------------
# compute_data_block_size  — JS L146–172
# ---------------------------------------------------------------------------


def compute_data_block_size(state, hdmi_params, classification):
    """Compute the total data block size for the first CEA block.

    Used externally by ``planning.compute_first_block_dtd_capacity`` to
    determine how many DTDs fit in the first CEA extension block.

    Parameters
    ----------
    state:
        Generator state dict.
    hdmi_params:
        ``None`` for DP; ``{"maxTmdsMhz": ..., "audioConfig": ...}`` for HDMI.
    classification:
        ``Classification`` object (may be ``None``).

    Returns
    -------
    int
        Total data block size in bytes.
    """
    size = 0

    # SVD: 1 byte header + 1 byte per VIC
    vic_count = len(classification.all_vics) if classification else 1
    size += 1 + vic_count

    if hdmi_params:
        size += 8  # HDMI VSDB (always 8 bytes)
        # HF-VSDB: 8 without FRL, 13 with FRL (payload 12 + tag)
        size += 13 if (classification and classification.needs_frl) else 8
        if hdmi_params.get("audioConfig"):
            size += 4  # Audio
            size += 4  # Speaker Allocation

    size += 3  # VCDB (always)
    size += 4  # Colorimetry (always — sRGB required for interop)
    if state and state.get("hdr"):
        size += 5  # HDR Static Metadata

    if needs_vfpdb_nvrdb(classification):
        size += 3  # VFPDB
        size += 3  # NVRDB

    return size


# ---------------------------------------------------------------------------
# build_cea_extension_block  — JS L184–288
# ---------------------------------------------------------------------------


def build_cea_extension_block(
    timings, display_size_mm, is_first, state, hdmi_params, classification
):
    """Build a CEA-861 extension block (128 bytes).

    Parameters
    ----------
    timings:
        List of timing dicts (up to 6 per block).
    display_size_mm:
        Dict with ``hMm`` and ``vMm`` keys.
    is_first:
        ``True`` for the first CEA extension block (includes data blocks).
    state:
        Generator state dict (``hdr``, ``colorDepth``, ``audio``, etc.).
    hdmi_params:
        ``None`` for DP; ``{"maxTmdsMhz": ..., "audioConfig": ...}`` for HDMI.
    classification:
        ``Classification`` object (may be ``None``).

    Returns
    -------
    bytes
        128-byte CEA extension block with valid checksum at byte 127.
    """
    buf = bytearray(128)

    # Tag (byte 0): CEA extension
    buf[0] = 0x02
    # Revision (byte 1): CEA-861-D
    buf[1] = 0x03

    data_block_end = 4  # Start of data block collection

    if is_first:
        offset = 4

        # 1. SVD with all VICs
        vic_list = list(classification.all_vics) if classification else [1]
        offset += write_svd_block(buf, offset, vic_list)

        # 2. HDMI VSDB — when HDMI
        if hdmi_params:
            offset += write_hdmi_vsdb(buf, offset, state, hdmi_params)

        # 3. HF-VSDB — when HDMI
        if hdmi_params:
            offset += write_hf_vsdb(buf, offset, state, hdmi_params, classification)

        # 4. Audio Data Block — when HDMI + audio
        if hdmi_params and hdmi_params.get("audioConfig"):
            offset += write_audio_block(buf, offset, hdmi_params["audioConfig"])

        # 5. Speaker Allocation — when HDMI + audio
        if hdmi_params and hdmi_params.get("audioConfig"):
            offset += write_speaker_alloc(buf, offset, hdmi_params["audioConfig"])

        # 6. VCDB (Video Capability Data Block) — always
        buf[offset] = (7 << 5) | 2  # 0xE2: extended tag, length 2
        buf[offset + 1] = 0x00  # Extended tag code 0 = VCDB
        buf[offset + 2] = 0x4A  # QS=1, S_IT=underscan, S_CE=underscan
        offset += 3

        # 7. Colorimetry Data Block — always
        buf[offset] = (7 << 5) | 3  # 0xE3: extended tag, length 3
        buf[offset + 1] = 0x05  # Extended tag code 5 = Colorimetry
        buf[offset + 2] = 0x80 if (state and state.get("hdr")) else 0x00  # BT.2020 RGB when HDR
        buf[offset + 3] = 0x20  # sRGB
        offset += 4

        # 8. HDR Static Metadata — when HDR
        if state and state.get("hdr"):
            buf[offset] = (7 << 5) | 4  # 0xE4: extended tag, length 4
            buf[offset + 1] = 0x06  # Extended tag code 6 = HDR Static Metadata
            buf[offset + 2] = 0x05  # SDR + PQ/ST2084 EOTFs
            buf[offset + 3] = 0x01  # Static Metadata Descriptor Type 1
            buf[offset + 4] = 0x00  # Desired Content Max Luminance (unspecified)
            offset += 5

        # 9. VFPDB — when preferred VIC has width/height ≥ 4096
        if needs_vfpdb_nvrdb(classification):
            svr = classification.preferred_vic
            offset += _write_ext_tag_data(buf, offset, 0x0D, svr)

        # 10. NVRDB — when preferred VIC has width/height ≥ 4096
        if needs_vfpdb_nvrdb(classification):
            svr = classification.preferred_vic
            offset += _write_ext_tag_data(buf, offset, 0x08, svr)

        data_block_end = offset

    # DTD offset (byte 2)
    buf[2] = data_block_end

    # Byte 3: underscan supported + basic audio flag + native DTD count
    native_dtds = 1 if (classification and classification.preferred_vic) else 0
    buf[3] = (0xC0 if (hdmi_params and hdmi_params.get("audioConfig")) else 0x80) | native_dtds

    # DTDs
    offset = data_block_end
    for timing in timings:
        if offset + 18 > 127:
            break
        encoded = encode_detailed_timing(timing, display_size_mm)
        buf[offset:offset + 18] = encoded
        offset += 18

    # Remaining bytes are already zero-padded (bytearray init)

    # Checksum (byte 127)
    buf[127] = compute_checksum(buf)

    return bytes(buf)
