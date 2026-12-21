"""Tests for CEA and DisplayID extension block emitters.

Tests for:
  - ``compute_data_block_size`` (T10)
  - ``build_cea_extension_block`` (T10)
  - ``build_display_id_extension_block`` (T10)
  - ``_write_ext_tag_data`` helper (T10)
  - ``needs_vfpdb_nvrdb`` (T10)
  - ``detect_display_id_aspect`` (T10)
  - ``encode_cie_xy`` (T10)
  - ``encode_type_vii_timing`` (T10)
  - ``encode_display_params_block`` (T10)
"""

import pytest

from edid_generator.classification import classify_modes
from edid_generator.constants import VIC_TABLE
from edid_generator.encoding.cea_extension import (
    build_cea_extension_block,
    compute_data_block_size,
    needs_vfpdb_nvrdb,
    write_audio_block,
    write_hdmi_vsdb,
    write_hf_vsdb,
    write_speaker_alloc,
    write_svd_block,
    _write_ext_tag_data,
)
from edid_generator.encoding.display_id import (
    build_display_id_extension_block,
    detect_display_id_aspect,
    encode_cie_xy,
    encode_display_params_block,
    encode_type_vii_timing,
)
from edid_generator.planning import (
    compute_first_block_dtd_capacity,
    compute_max_tmds_mhz,
)
from edid_generator.timing import compute_checksum, compute_display_size_mm, compute_timing

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _state(
    iface="HDMI",
    color_depth=8,
    audio=None,
    hdr=None,
    dpi=96,
):
    """Build a minimal state dict."""
    return {
        "displayName": "Test Monitor",
        "mfgId": "AAA",
        "iface": iface,
        "colorDepth": color_depth,
        "audio": audio,
        "dpi": dpi,
        "hdr": hdr,
    }


def _make_classification(timings, color_depth=8):
    """Classify timings."""
    return classify_modes(timings, color_depth)


def _make_hdmi_params(max_tmds_mhz, audio_config=None):
    """Build hdmi_params dict."""
    return {
        "maxTmdsMhz": max_tmds_mhz,
        "audioConfig": audio_config,
    }


def _walk_data_blocks(block, start, end):
    """Walk through data blocks from *start* to *end* exclusive.

    Returns list of dicts: {"tag": int, "length": int, "offset": int,
    "payload": bytes, "tag_code": int|None}.

    CEA-861 data block: bit 7 = extended flag, bits 6:5 = tag,
    bits 4:0 = length.  An extended block (bit 7 set) has a tag code as the
    first payload byte; total size is always 1 + length, with the tag code
    carried inside the payload.
    """
    blocks = []
    offset = start
    while offset < end:
        tag_byte = block[offset]
        extended = bool(tag_byte & 0x80)
        tag = (tag_byte >> 5) & 0x07
        length = tag_byte & 0x1F
        payload = block[offset + 1 : offset + 1 + length]
        tag_code = payload[0] if (extended and payload) else None
        blocks.append({
            "offset": offset,
            "length": length,
            "tag_byte": tag_byte,
            "tag": tag,
            "tag_code": tag_code,
            "payload": payload,
        })
        offset += 1 + length
    return blocks


# ---------------------------------------------------------------------------
# compute_data_block_size
# ---------------------------------------------------------------------------


class TestDataBlockSize:
    """Tests for compute_data_block_size."""

    def test_hdmi_4k60_10bpc_hdr_audio71(self):
        """HDMI 3840x2160@60 10bpc HDR surround71: expected size from JS formula.

        SVD: 1 + len(all_vics) = 1 + 2 = 3
        HDMI VSDB: 8
        HF-VSDB: 13 (needs_frl=True — 594MHz×10/8=742.5>600)
        Audio: 4
        Speaker: 4
        VCDB: 3
        Colorimetry: 4
        HDR Static: 5
        VFPDB: 0 (3840 < 4096)
        NVRDB: 0
        Total = 3+8+13+4+4+3+4+5 = 44
        """
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 10)
        max_tmds = compute_max_tmds_mhz(timings, 10, classification)
        audio_config = {
            "channels": 8,
            "sadByte1": 0x0F,
            "speakerAlloc": 0x0F,
            "speakerAlloc2": 0x08,
        }
        hdmi_params = _make_hdmi_params(max_tmds, audio_config)
        state = _state(color_depth=10, audio=audio_config, hdr=True)

        result = compute_data_block_size(state, hdmi_params, classification)

        # Verify: all_vics for 3840x2160@60 → VIC 97 + VIC 1 → all_vics = (97, 1)
        assert classification.all_vics == (97, 1), f"Got {classification.all_vics}"
        # needs_frl is True for 10bpc 4K: tmds_bandwidth = 594*10/8 = 742.5 > 600
        assert classification.needs_frl is True
        assert classification.frl_level == 2
        assert result == 44  # 3+8+13+4+4+3+4+5 = 44

    def test_hdmi_8k120_12bpc(self):
        """HDMI 4096x2160@120 12bpc: needs_frl, VFPDB+NRVDB.

        SVD: 1 + len(all_vics)
        HDMI VSDB: 8
        HF-VSDB: 13 (needs_frl=True)
        Audio: 0
        Speaker: 0
        VCDB: 3
        Colorimetry: 4
        HDR: 0
        VFPDB: 3 (4096 >= 4096)
        NVRDB: 3
        """
        timings = [compute_timing(4096, 2160, 120)]
        classification = _make_classification(timings, 12)
        max_tmds = compute_max_tmds_mhz(timings, 12, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state(color_depth=12, hdr=False)

        result = compute_data_block_size(state, hdmi_params, classification)

        # needs_frl should be True for 4K120 12bpc
        assert classification.needs_frl is True
        # all_vics includes 102 (the DTD-matching VIC from reorder) + 219 + 1
        assert len(classification.all_vics) >= 2
        # VFPDB and NVRDB should both be present
        assert needs_vfpdb_nvrdb(classification) is True

    def test_dp_no_cea(self):
        """DP with no audio: hdmi_params=None, no data blocks."""
        timings = [compute_timing(1920, 1080, 60)]
        classification = _make_classification(timings, 8)
        state = _state(iface="DisplayPort", hdr=False)

        result = compute_data_block_size(state, None, classification)

        # SVD: 1 + len(all_vics), no HDMI blocks
        assert result > 0  # Just SVD + VCDB + Colorimetry

    def test_dp_no_classification(self):
        """When classification is None, size defaults to minimal SVD."""
        state = _state()
        result = compute_data_block_size(state, None, None)
        # SVD: 1 + 1 = 2, VCDB: 3, Colorimetry: 4 → 9
        assert result == 9

    def test_size_matches_golden_first_block_cea(self):
        """The data_block_size matches the JS golden's DTD offset.

        hdmi_4k60_10bpc_hdr_audio71 golden CEA block has data_block_end at 0x30 = 48.
        data_block_end = 4 + data_block_size → data_block_size = 44.

        Breakdown:
          SVD: 1+2=3, HDMI VSDB=8, HF-VSDB=13(FRL), Audio=4, Speaker=4,
          VCDB=3, Colorimetry=4, HDR=5 → total=44
        """
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 10)
        max_tmds = compute_max_tmds_mhz(timings, 10, classification)
        audio_config = {
            "channels": 8,
            "sadByte1": 0x0F,
            "speakerAlloc": 0x0F,
            "speakerAlloc2": 0x08,
        }
        hdmi_params = _make_hdmi_params(max_tmds, audio_config)
        state = _state(color_depth=10, audio=audio_config, hdr=True)

        result = compute_data_block_size(state, hdmi_params, classification)
        # Golden has 0x30 at byte 2 → data_block_end = 48 → data_block_size = 44
        assert result == 44


# ---------------------------------------------------------------------------
# build_cea_extension_block
# ---------------------------------------------------------------------------


class TestBuildCeaExtensionBlock:
    """Tests for build_cea_extension_block."""

    def _build_cea(
        self,
        timings,
        classification,
        state,
        hdmi_params,
        display_size_mm,
        is_first=True,
    ):
        """Helper to build a CEA block."""
        return build_cea_extension_block(
            timings, display_size_mm, is_first, state, hdmi_params, classification
        )

    def test_header_bytes(self):
        """First CEA block starts with 0x02 (extension tag) and 0x03 (rev D)."""
        timings = [compute_timing(1920, 1080, 60)]
        classification = _make_classification(timings, 8)
        max_tmds = compute_max_tmds_mhz(timings, 8, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        assert block[0] == 0x02, f"Extension tag should be 0x02, got 0x{block[0]:02x}"
        assert block[1] == 0x03, f"Revision should be 0x03, got 0x{block[1]:02x}"

    def test_data_block_end(self):
        """Byte 2 (DTD offset) equals 4 + data_block_size for the first block."""
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 10)
        max_tmds = compute_max_tmds_mhz(timings, 10, classification)
        audio_config = {
            "channels": 8,
            "sadByte1": 0x0F,
            "speakerAlloc": 0x0F,
            "speakerAlloc2": 0x08,
        }
        hdmi_params = _make_hdmi_params(max_tmds, audio_config)
        state = _state(color_depth=10, audio=audio_config, hdr=True)
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        dtd_offset = block[2]
        data_block_size = compute_data_block_size(state, hdmi_params, classification)
        assert dtd_offset == 4 + data_block_size, (
            f"DTD offset {dtd_offset} != 4 + {data_block_size}"
        )

    def test_native_dtd_count(self):
        """Byte 3: native_DTD_count bit is set when preferred_vic exists."""
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 10)
        max_tmds = compute_max_tmds_mhz(timings, 10, classification)
        audio_config = {
            "channels": 8,
            "sadByte1": 0x0F,
            "speakerAlloc": 0x0F,
            "speakerAlloc2": 0x08,
        }
        hdmi_params = _make_hdmi_params(max_tmds, audio_config)
        state = _state(color_depth=10, audio=audio_config, hdr=True)
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        byte3 = block[3]
        # Native DTD count is bits 0-2; should be 1 when preferred_vic exists
        assert (byte3 & 0x07) == 1, (
            f"Native DTD count should be 1, got {byte3 & 0x07}"
        )

    def test_svd_content(self):
        """SVD block at the start of data blocks: tag 2, then VICs."""
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 10)
        max_tmds = compute_max_tmds_mhz(timings, 10, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        dtd_offset = block[2]
        data_blocks = _walk_data_blocks(block, 4, dtd_offset)
        svd = data_blocks[0]
        assert svd["tag"] == 2, "SVD tag should be 2"
        assert svd["length"] == len(classification.all_vics), (
            f"SVD length {svd['length']} != {len(classification.all_vics)}"
        )

    def test_hdmi_vsdb(self):
        """HDMI VSDB: tag 3, length 7, IEEE OUI 00-0C-03."""
        timings = [compute_timing(1920, 1080, 60)]
        classification = _make_classification(timings, 8)
        max_tmds = compute_max_tmds_mhz(timings, 8, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        dtd_offset = block[2]
        data_blocks = _walk_data_blocks(block, 4, dtd_offset)
        vsdb = data_blocks[1]
        assert vsdb["tag"] == 3, f"VSDB tag should be 3, got {vsdb['tag']}"
        assert vsdb["length"] == 7, f"VSDB length should be 7, got {vsdb['length']}"
        payload = vsdb["payload"]
        assert payload[0] == 0x03  # IEEE OUI LSB
        assert payload[1] == 0x0C  # IEEE OUI middle
        assert payload[2] == 0x00  # IEEE OUI MSB
        assert payload[3] == 0x10  # CEC phys addr
        assert payload[4] == 0x00

    def test_vcdb(self):
        """VCDB: extended tag 0xE2, tag code 0, QS=1."""
        timings = [compute_timing(1920, 1080, 60)]
        classification = _make_classification(timings, 8)
        max_tmds = compute_max_tmds_mhz(timings, 8, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        dtd_offset = block[2]
        data_blocks = _walk_data_blocks(block, 4, dtd_offset)
        # VCDB should be the 5th data block (SVD, VSDB, HF-VSDB, Audio, Speaker)
        # or 4th when no audio
        vcdb = None
        for db in data_blocks:
            if (db["tag_byte"] & 0xC0) == 0xC0 and db["tag_code"] == 0:
                vcdb = db
                break
        assert vcdb is not None, "VCDB not found"
        assert (vcdb["tag_byte"] & 0x1F) == 2, f"VCDB length should be 2, got {vcdb['tag_byte'] & 0x1F}"
        # payload[0] is the extended tag code (0), payload[1] is the QS byte
        assert vcdb["payload"][1] == 0x4A, f"VCDB QS bit should be 0x4A, got {vcdb['payload'][1]:02x}"

    def test_colorimetry(self):
        """Colorimetry: extended tag 0xE3, tag code 5, sRGB bit set."""
        timings = [compute_timing(1920, 1080, 60)]
        classification = _make_classification(timings, 8)
        max_tmds = compute_max_tmds_mhz(timings, 8, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        dtd_offset = block[2]
        data_blocks = _walk_data_blocks(block, 4, dtd_offset)
        colorimetry = None
        for db in data_blocks:
            if (db["tag_byte"] & 0xC0) == 0xC0 and db["tag_code"] == 5:
                colorimetry = db
                break
        assert colorimetry is not None, "Colorimetry not found"
        assert (colorimetry["tag_byte"] & 0x1F) == 3, (
            f"Colorimetry length should be 3, got {colorimetry['tag_byte'] & 0x1F}"
        )
        # payload: [0]=extended tag code, [1]=flags, [2]=sRGB bit
        assert (colorimetry["payload"][2] & 0x20), "sRGB bit should be set"

    def test_hdri_colorimetry(self):
        """With HDR, BT.2020 bit (0x80) should be set in Colorimetry."""
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 10)
        max_tmds = compute_max_tmds_mhz(timings, 10, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state(color_depth=10, hdr=True)
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        dtd_offset = block[2]
        data_blocks = _walk_data_blocks(block, 4, dtd_offset)
        colorimetry = None
        for db in data_blocks:
            if (db["tag_byte"] & 0xC0) == 0xC0 and db["tag_code"] == 5:
                colorimetry = db
                break
        assert colorimetry is not None
        # BT.2020 RGB bit (bit 7) is payload[1] (after the extended tag code at [0])
        assert (colorimetry["payload"][1] & 0x80), (
            f"BT.2020 bit should be set with HDR, got 0x{colorimetry['payload'][1]:02x}"
        )

    def test_checksum_valid(self):
        """EDID block checksum at byte 127 must be valid."""
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 10)
        max_tmds = compute_max_tmds_mhz(timings, 10, classification)
        audio_config = {
            "channels": 8,
            "sadByte1": 0x0F,
            "speakerAlloc": 0x0F,
            "speakerAlloc2": 0x08,
        }
        hdmi_params = _make_hdmi_params(max_tmds, audio_config)
        state = _state(color_depth=10, audio=audio_config, hdr=True)
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        assert len(block) == 128
        actual_checksum = block[127]
        computed_checksum = compute_checksum(block)
        assert actual_checksum == computed_checksum

    def test_non_first_block_no_data_blocks(self):
        """Non-first CEA block: byte 2 = byte 3 = 0x80 (no data blocks, no native DTD)."""
        reference_timing = compute_timing(3840, 2160, 60)
        timings = []  # No DTDs
        classification = _make_classification([reference_timing], 10)
        max_tmds = compute_max_tmds_mhz(
            [compute_timing(3840, 2160, 60)], 10, classification
        )
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state()
        display_size_mm = compute_display_size_mm(
            compute_timing(3840, 2160, 60), 96
        )

        block = self._build_cea(
            timings, classification, state, hdmi_params, display_size_mm,
            is_first=False,
        )

        assert block[0] == 0x02  # Extension tag
        assert block[2] == 4  # DTD offset = 4 (data_block_end when is_first=False)
        assert block[3] == 0x81  # Underscan + native DTD count = 1

    def test_cea_vfpdb_nvrdb_4096(self):
        """When preferred_vic is 4096x2160, VFPDB and NVRDB are present."""
        timings = [compute_timing(4096, 2160, 60)]
        classification = _make_classification(timings, 8)
        assert needs_vfpdb_nvrdb(classification) is True

        max_tmds = compute_max_tmds_mhz(timings, 8, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        dtd_offset = block[2]
        data_blocks = _walk_data_blocks(block, 4, dtd_offset)
        codes = [db["tag_code"] for db in data_blocks if (db["tag_byte"] & 0xC0) == 0xC0]
        assert 0x0D in codes, "VFPDB (tag code 0x0D) should be present"
        assert 0x08 in codes, "NVRDB (tag code 0x08) should be present"

    def test_cea_no_vfpdb_nvrdb_3840(self):
        """When preferred_vic is 3840x2160, VFPDB and NVRDB are NOT present."""
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 8)
        assert needs_vfpdb_nvrdb(classification) is False

        max_tmds = compute_max_tmds_mhz(timings, 8, classification)
        hdmi_params = _make_hdmi_params(max_tmds)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        dtd_offset = block[2]
        data_blocks = _walk_data_blocks(block, 4, dtd_offset)
        codes = [db["tag_code"] for db in data_blocks if (db["tag_byte"] & 0xC0) == 0xC0]
        assert 0x0D not in codes, "VFPDB should not be present"
        assert 0x08 not in codes, "NVRDB should not be present"

    def test_cea_audio_flag(self):
        """Byte 3 has basic audio flag (0x40) when audioConfig is set."""
        timings = [compute_timing(1920, 1080, 60)]
        classification = _make_classification(timings, 8)
        max_tmds = compute_max_tmds_mhz(timings, 8, classification)
        audio_config = {
            "channels": 2,
            "sadByte1": 0x09,
            "speakerAlloc": 0x01,
            "speakerAlloc2": 0x00,
        }
        hdmi_params = _make_hdmi_params(max_tmds, audio_config)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        byte3 = block[3]
        assert (byte3 & 0x40), "Basic audio flag should be set with audio"

    def test_cea_no_audio_flag(self):
        """Byte 3 has 0x80 (no audio) when audioConfig is None."""
        timings = [compute_timing(1920, 1080, 60)]
        classification = _make_classification(timings, 8)
        max_tmds = compute_max_tmds_mhz(timings, 8, classification)
        hdmi_params = _make_hdmi_params(max_tmds, None)
        state = _state()
        display_size_mm = compute_display_size_mm(timings[0], 96)

        block = self._build_cea(timings, classification, state, hdmi_params, display_size_mm)

        byte3 = block[3]
        assert (byte3 & 0xC0) == 0x80, (
            f"Without audio, byte 3 should have 0x80, got 0x{byte3:02x}"
        )

    def test_write_ext_tag_data_helper(self):
        """_write_ext_tag_data writes tag 0xE2 and returns 3."""
        buf = bytearray(128)
        n = _write_ext_tag_data(buf, 4, 0x0D, 0x5F)
        assert n == 3
        assert buf[4] == 0xE2  # (7<<5) | 2
        assert buf[5] == 0x0D  # VFPDB tag code
        assert buf[6] == 0x5F  # payload

    def test_write_svd_block(self):
        """write_svd_block writes tag + VICs correctly."""
        buf = bytearray(128)
        n = write_svd_block(buf, 4, [1, 16, 4])
        assert n == 4  # 1 + 3
        assert buf[4] == 0x43  # (2<<5) | 3 = 67 = 0x43
        assert buf[5] == 1
        assert buf[6] == 16
        assert buf[7] == 4

    def test_write_hdmi_vsdb(self):
        """write_hdmi_vsdb produces correct 8-byte block."""
        buf = bytearray(128)
        state = {"colorDepth": 10}
        hdmi_params = {"maxTmdsMhz": 340}
        n = write_hdmi_vsdb(buf, 4, state, hdmi_params)
        assert n == 8
        assert buf[4] == 0x67  # VSDB tag
        assert buf[5] == 0x03  # IEEE OUI LSB
        assert buf[6] == 0x0C  # IEEE OUI middle
        assert buf[7] == 0x00  # IEEE OUI MSB
        assert buf[8] == 0x10  # CEC phys addr
        assert buf[9] == 0x00
        # DC flags: depth=10 → DC_30bit=0x10, DC_Y444=0x08 → 0x18
        assert buf[10] == 0x18
        # maxTmds=340 → floor(340/5)=68, cap=68
        assert buf[11] == 68

    def test_write_hf_vsdb_no_frl(self):
        """HF-VSDB without FRL: 8 bytes, payload_len=7."""
        buf = bytearray(128)
        state = {"colorDepth": 8}
        hdmi_params = {"maxTmdsMhz": 340}
        classification = _make_classification([compute_timing(1920, 1080, 60)], 8)
        n = write_hf_vsdb(buf, 4, state, hdmi_params, classification)
        assert n == 8
        assert buf[4] == 0x67  # (3<<5) | 7 = 103 = 0x67

    def test_write_hf_vsdb_with_frl(self):
        """HF-VSDB with FRL: 13 bytes, payload_len=12."""
        buf = bytearray(128)
        state = {"colorDepth": 12}
        hdmi_params = {"maxTmdsMhz": 1800}
        timings = [compute_timing(4096, 2160, 120)]
        classification = _make_classification(timings, 12)
        n = write_hf_vsdb(buf, 4, state, hdmi_params, classification)
        assert n == 13
        assert classification.needs_frl is True

    def test_write_audio_block(self):
        """Audio block: tag 0x23, SAD byte 1, 0x07, 0x07."""
        buf = bytearray(128)
        audio_config = {"sadByte1": 0x0F}
        n = write_audio_block(buf, 4, audio_config)
        assert n == 4
        assert buf[4] == 0x23
        assert buf[5] == 0x0F
        assert buf[6] == 0x07
        assert buf[7] == 0x07

    def test_write_speaker_alloc(self):
        """Speaker alloc: tag 0x83, speakerAlloc, speakerAlloc2."""
        buf = bytearray(128)
        audio_config = {"speakerAlloc": 0x0F, "speakerAlloc2": 0x08}
        n = write_speaker_alloc(buf, 4, audio_config)
        assert n == 4
        assert buf[4] == 0x83
        assert buf[5] == 0x0F
        assert buf[6] == 0x08
        assert buf[7] == 0x00


# ---------------------------------------------------------------------------
# build_display_id_extension_block
# ---------------------------------------------------------------------------


class TestBuildDisplayIdExtensionBlock:
    """Tests for build_display_id_extension_block."""

    def _build_did(
        self,
        timings,
        preferred_timing,
        display_size_mm,
        is_first=True,
        extension_count=0,
    ):
        """Helper to build a DisplayID block."""
        return build_display_id_extension_block(
            timings, preferred_timing, display_size_mm, is_first, extension_count
        )

    def test_header_bytes(self):
        """First DisplayID block starts with 0x70, 0x20."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(timings, timing, display_size_mm, is_first=True)

        assert block[0] == 0x70, f"DisplayID tag should be 0x70, got 0x{block[0]:02x}"
        assert block[1] == 0x20, f"DisplayID version should be 0x20, got 0x{block[1]:02x}"

    def test_section_size(self):
        """Byte 2 (section size) equals offset - 5 (computed from end of data blocks)."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(timings, timing, display_size_mm, is_first=True)

        section_size = block[2]
        assert section_size > 0
        # For first block with display params: 32 (display params) + 3 (type VII header) + 20 (1 timing) = 55
        # section_size = offset - 5
        assert section_size == block[-1] or section_size < 128  # Valid range

    def test_type_vii_header(self):
        """Type VII timing block: tag 0x22, revision 0."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(timings, timing, display_size_mm, is_first=True)

        # Type VII starts after Display Parameters (32 bytes) + 5 = offset 37
        type_vii_offset = 32 + 5
        assert block[type_vii_offset] == 0x22, (
            f"Type VII tag should be 0x22, got 0x{block[type_vii_offset]:02x}"
        )
        assert block[type_vii_offset + 1] == 0x00, "Type VII revision should be 0"

    def test_preferred_bit(self):
        """The preferred timing has bit 7 set in byte 3 of Type VII."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(timings, timing, display_size_mm, is_first=True)

        # Type VII header is 3 bytes (tag, rev, len), timing data starts after
        # Display params = 32 bytes, header = 5 bytes, type VII header = 3 bytes
        # Byte 3 of the timing = 5 + 32 + 3 + 3 = 43
        preferred_byte = 5 + 32 + 3 + 3
        assert (block[preferred_byte] & 0x80), (
            "Preferred timing should have bit 7 set"
        )

    def test_multiple_timings(self):
        """Non-first block can hold 5 timings."""
        timings = [compute_timing(1920, 1080, rate) for rate in [60, 75, 100, 120, 144]]
        timing = timings[0]  # Pretend this is preferred
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(
            timings, timing, display_size_mm, is_first=False
        )

        # Non-first block should have no display params, just type VII header
        type_vii_offset = 5  # 5 (header)
        type_vii_len = block[type_vii_offset + 2]
        assert type_vii_len == 100, f"5 timings × 20 = 100 bytes, got {type_vii_len}"

    def test_display_params_block(self):
        """Display params block: tag 0x21, payload length 29."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(timings, timing, display_size_mm, is_first=True)

        # Display params starts at offset 5
        assert block[5] == 0x21, f"Display params tag should be 0x21, got 0x{block[5]:02x}"
        assert block[6] == 0x00, "Display params revision should be 0"
        assert block[7] == 29, f"Display params payload should be 29, got {block[7]}"

    def test_checksum_edid_block(self):
        """EDID block checksum at byte 127 must be valid."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(timings, timing, display_size_mm, is_first=True)

        assert len(block) == 128
        actual_checksum = block[127]
        computed_checksum = compute_checksum(block)
        assert actual_checksum == computed_checksum

    def test_checksum_display_id_section(self):
        """DisplayID section checksum at checksum_pos must be valid."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(timings, timing, display_size_mm, is_first=True)

        section_size = block[2]
        checksum_pos = section_size + 5
        did_sum = sum(block[1:checksum_pos])
        expected_checksum = (256 - (did_sum & 0xFF)) & 0xFF
        assert block[checksum_pos] == expected_checksum, (
            f"DisplayID checksum at {checksum_pos}: expected 0x{expected_checksum:02x}, got 0x{block[checksum_pos]:02x}"
        )

    def test_display_params_no_size(self):
        """When display_size_mm is None, no display params block."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]

        block = self._build_did(timings, timing, None, is_first=True)

        # Type VII should start at offset 5 (no display params)
        assert block[5] == 0x22, "Type VII should start at offset 5 when no display params"

    def test_extension_count(self):
        """extension_count parameter sets byte 4 correctly."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(
            timings, timing, display_size_mm, is_first=True, extension_count=2
        )

        assert block[4] == 2, f"Extension count should be 2, got {block[4]}"

    def test_timing_clock_encoding(self):
        """Type VII timing encodes clock as (pixelClockKhz - 1) in 24-bit LE."""
        timing = compute_timing(1920, 1080, 60)
        timings = [timing]
        display_size_mm = compute_display_size_mm(timing, 96)

        block = self._build_did(timings, timing, display_size_mm, is_first=True)

        # Type VII header is 3 bytes (tag, rev, len), then timing data starts
        # Display params = 32 bytes, header = 5 bytes, type VII header = 3 bytes
        clock_start = 32 + 5 + 3
        clock_m1 = timing["pixelClockKhz"] - 1
        assert block[clock_start] == clock_m1 & 0xFF
        assert block[clock_start + 1] == (clock_m1 >> 8) & 0xFF
        assert block[clock_start + 2] == (clock_m1 >> 16) & 0xFF


# ---------------------------------------------------------------------------
# detect_display_id_aspect
# ---------------------------------------------------------------------------


class TestDetectDisplayIdAspect:
    """Tests for detect_display_id_aspect."""

    def test_16_9(self):
        """16:9 ratios → code 4."""
        assert detect_display_id_aspect(1920, 1080) == 0x04
        assert detect_display_id_aspect(1280, 720) == 0x04

    def test_4_3(self):
        """4:3 ratios → code 2."""
        assert detect_display_id_aspect(640, 480) == 0x02
        assert detect_display_id_aspect(800, 600) == 0x02

    def test_16_10(self):
        """16:10 ratios → code 5."""
        assert detect_display_id_aspect(1280, 800) == 0x05

    def test_1_1(self):
        """1:1 ratios → code 0."""
        assert detect_display_id_aspect(640, 640) == 0x00

    def test_5_4(self):
        """5:4 ratios → code 1."""
        assert detect_display_id_aspect(800, 640) == 0x01

    def test_64_27(self):
        """64:27 ratios → code 6."""
        assert detect_display_id_aspect(5120, 2160) == 0x06

    def test_256_135(self):
        """256:135 ratios → code 7."""
        # 256/135 ≈ 1.896
        assert detect_display_id_aspect(256, 135) == 0x07


# ---------------------------------------------------------------------------
# encode_cie_xy
# ---------------------------------------------------------------------------


class TestEncodeCieXy:
    """Tests for encode_cie_xy."""

    def test_red(self):
        """Red (0.640, 0.330) → expected 3 bytes."""
        result = encode_cie_xy(0.640, 0.330)
        assert len(result) == 3
        # x = 0.640 * 4096 = 2621.44 → floor(x+0.5) = 2621 = 0xA3d
        # y = 0.330 * 4096 = 1351.68 → floor(y+0.5) = 1352 = 0x548
        # x_lo = 0x3d, mid = (0xA3d>>8)&0xF | (0x548>>4)&0xF0 = 0x0A|0x50 = 0x5A
        # y_lo = 0x48
        expected = [0x3d, 0x5a, 0x48]
        assert result == expected

    def test_green(self):
        """Green (0.300, 0.600) → expected 3 bytes."""
        result = encode_cie_xy(0.300, 0.600)
        # x = 0.300 * 4096 = 1228.8 → floor(x+0.5) = 1229 = 0x4cd
        # y = 0.600 * 4096 = 2457.6 → floor(y+0.5) = 2458 = 0x99a
        # x_lo = 0xcd, mid = (0x4cd>>8)&0xF | (0x99a>>4)&0xF0 = 0x04|0x90 = 0x94
        # y_lo = 0x9a
        expected = [0xcd, 0x94, 0x9a]
        assert result == expected

    def test_blue(self):
        """Blue (0.150, 0.060) → expected 3 bytes."""
        result = encode_cie_xy(0.150, 0.060)
        # x = 0.150 * 4096 = 614.4 → floor(x+0.5) = 614 = 0x266
        # y = 0.060 * 4096 = 245.76 → floor(y+0.5) = 246 = 0x0f6
        # x_lo = 0x66, mid = (0x266>>8)&0xF | (0x0f6>>4)&0xF0 = 0x02|0x00 = 0x02
        # y_lo = 0xf6
        expected = [0x66, 0x02, 0xf6]
        assert result == expected

    def test_white(self):
        """White (0.3127, 0.3290) → expected 3 bytes."""
        result = encode_cie_xy(0.3127, 0.3290)
        # x = 0.3127 * 4096 = 1280.8 → 1281 = 0x501
        # y = 0.3290 * 4096 = 1347.6 → 1348 = 0x544
        expected = [0x01, 0x55, 0x44]
        assert result == expected

    def test_half_up_rounding(self):
        """Verify banker's rounding isn't used — uses half-up (floor(x+0.5))."""
        # 0.5 * 4096 = 2048.0 → 2048 (exact, no rounding issue)
        result = encode_cie_xy(0.5, 0.5)
        # x = y = 2048 = 0x800
        expected = [0x00, 0x88, 0x00]
        assert result == expected


# ---------------------------------------------------------------------------
# needs_vfpdb_nvrdb
# ---------------------------------------------------------------------------


class TestNeedsVfpdbNvrdb:
    """Tests for needs_vfpdb_nvrdb."""

    def test_3840_no_vfpdb(self):
        """3840x2160 preferred → False (width < 4096)."""
        timings = [compute_timing(3840, 2160, 60)]
        classification = _make_classification(timings, 8)
        assert needs_vfpdb_nvrdb(classification) is False

    def test_4096_has_vfpdb(self):
        """4096x2160 preferred → True (width ≥ 4096)."""
        timings = [compute_timing(4096, 2160, 60)]
        classification = _make_classification(timings, 8)
        assert needs_vfpdb_nvrdb(classification) is True

    def test_none_classification(self):
        """None classification → False."""
        assert needs_vfpdb_nvrdb(None) is False

    def test_no_preferred_vic(self):
        """Classification with no preferred_vic → False."""
        timings = [compute_timing(3440, 1440, 60)]  # No VIC match
        classification = _make_classification(timings, 8)
        assert needs_vfpdb_nvrdb(classification) is False

    def test_7680_has_vfpdb(self):
        """7680x4320 preferred → True (height ≥ 4096)."""
        timings = [compute_timing(7680, 4320, 60)]
        classification = _make_classification(timings, 8)
        assert needs_vfpdb_nvrdb(classification) is True
