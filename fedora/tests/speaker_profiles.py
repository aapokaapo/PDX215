# SPDX-License-Identifier: GPL-2.0-only
"""Inspect local XQ-BC52 speaker firmware offline. Never access a mixer or TA."""
import argparse
import json
from pathlib import Path
import struct

# Sony XQ-BC52 nominal monitor ranges for signed 16-bit SD1 captures.
VMON_MV = 12300
IMON_MA = 2100
VMON_MV_PER_COUNT = VMON_MV / 32768
IMON_MA_PER_COUNT = IMON_MA / 32768
YM_BASE = 0x4e
CSPL_VERSION = 0x1d2f00


def packed_words(data):
    """Three big-endian HALO registers hold four 24-bit words."""
    for a, b, c in struct.iter_unpack(">III", data):
        group = a | (b << 32) | (c << 64)
        for shift in range(0, 96, 24):
            yield (group >> shift) & 0xffffff


def check_coefficients(records, offsets, protection, side):
    # Both Sony wm_adsp and upstream cs_dsp round the packed base down
    # to a register boundary before adding the WMDR byte offset.
    packed = records[0x12]
    start = ((YM_BASE * 3) & ~3) + offsets[0x12]
    tail = YM_BASE * 4 + offsets[0x06]
    if (start != 180 * 3 or len(packed) != (4404 if protection else 816)
            or tail != (start + len(packed)) // 3 * 4 or len(records[0x06]) != 8):
        raise ValueError("Unexpected packed or unpacked YM range")
    words = list(packed_words(packed))
    if words[0] != len(words) + 2 or words[3] != 1236 or words[9:11] != [48000, 32]:
        raise ValueError("Unexpected tuning layout")

    # Check both payloads independently of the filename and JSON.
    # The final channel words are reversed between the two profiles.
    position, left, right = (603, 0xaed5, 0x98fa) if protection else (263, 0x2527, 0x2279)
    expected_tail = (0x80000 if protection else 3,
                     0x800000 if (side == "L") == protection else 0x7fffff)
    if (words[position] != (left if side == "L" else right)
            or struct.unpack(">II", records[0x06]) != expected_tail):
        raise ValueError("Wrong speaker tuning payload")

    # Zero-based indices within the packed record. These fixed-point
    # interpretations are hypotheses, so check the exact integers too.
    ratio = VMON_MV / IMON_MA
    index = 600 if protection else 50
    if words[index-2:index+1] != [32, 3 if protection else 1, round(ratio * (1 << 18))]:
        raise ValueError("Unexpected monitor ratio in tuning")
    if protection:
        current = round(IMON_MA * (1 << 21) / 1000)
        voltage = round(VMON_MV * (1 << 19) / 1000)
        if (words[643:647] != [7, 6, 8, current]
                or words[1014:1018] != [7, 6, 10, current]
                or words[1042:1046] != [7, 9, 11, voltage]
                or words[1070] != int(ratio * (1 << 19))):
            raise ValueError("Unexpected protection monitor coefficients")


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate tuning metadata field")
    return fields


def check_tuning(blob, name, side, mode):
    """Check the four records in the pinned Sony WMDR coefficient files."""
    # See wmfw_coeff_item and cs_dsp_load_coeff(). Length excludes padding.
    item = struct.Struct("<HH4I")
    pos = 16
    if blob[:pos] != struct.pack("<4sIII", b"WMDR", pos, 0x01001b00, 0x04030000):
        raise ValueError(f"Invalid WMDR header: {name}")
    records = {}
    offsets = {}
    for kind, algorithm in ((0xfe00, 0), (0x12, 0xcd), (0x06, 0xcd), (0xfc00, 0)):
        if pos + item.size > len(blob):
            raise ValueError(f"Missing WMDR record: {name}")
        offset, tag, alg, version, rate, length = item.unpack_from(blob, pos)
        if (version != (CSPL_VERSION << 8 if algorithm else 0)
                or rate or (not algorithm and offset)):
            raise ValueError(f"Unexpected WMDR record layout: {name}")
        offsets[kind] = offset
        start = pos + item.size
        end = start + length
        pos = (end + 3) & ~3
        if (tag, alg) != (kind, algorithm) or not length or pos > len(blob):
            raise ValueError(f"Invalid WMDR record: {name}")
        records[kind] = blob[start:end]
    if pos != len(blob):
        raise ValueError(f"Trailing WMDR data: {name}")

    channel = "Left" if side == "L" else "Right"
    protection = mode == "prot"
    check_coefficients(records, offsets, protection, side)
    parts = records[0xfe00].rsplit(b"\\", 3)
    prefix = "Prot&Act" if protection else "Calibration"
    if (parts[-3:-1] != [b"PDX-215_PVT", f"Tuning{channel}".encode()]
            or not parts[-1].startswith(f"{channel}_{prefix}".encode())
            or not parts[-1].endswith(b".bin")):
        raise ValueError(f"Wrong speaker tuning: {name}")
    metadata = json.loads(records[0xfc00].removesuffix(b"\0"), object_pairs_hook=unique_fields)
    profile = "Prot&Act_Final" if protection else "Calibration"
    expected = {
        "client_tuning_name": f"PDX-215_{channel}_{profile}",
        "amplifier_model": "CS35L41B",
        "platform": "halo",
        "sample_rate": 48000,
        "signal_chain": "Enhance Protect Lite Mono" if protection else "Calibration",
        # Both calibration filenames say 18pt5. Use the embedded metadata.
        "amplifier_gain": 18.5 if protection else 17.5,
    }
    if not isinstance(metadata, dict) or any(metadata.get(k) != v for k, v in expected.items()):
        raise ValueError(f"Wrong speaker tuning metadata: {name}")


def program_memory(blob, protection):
    """Check the HALO algorithm layout before interpreting either memory."""
    if (blob[:8] != b"WMFW\x28\0\0\0" or blob[10:12] != b"\x04\x03"
            or len(blob) < 40):
        raise ValueError("Invalid WMFW header")
    xm_size, ym_size = struct.unpack_from("<II", blob, 12)
    if (xm_size, ym_size) != ((0x5a4, 0x7fc) if protection else (0x524, 0x7f8)):
        raise ValueError("Unexpected DSP memory sizes")
    pos = 40
    xm = {}
    while pos < len(blob):
        if len(blob) - pos < 8:
            raise ValueError("Short WMFW region header")
        tag, size = struct.unpack_from("<II", blob, pos)
        pos += 8
        end = pos + size
        if not size or end > len(blob):
            raise ValueError("Invalid WMFW region size")
        kind, offset = tag >> 24, tag & 0xffffff
        if kind == 0x11:  # WMFW_HALO_XM_PACKED
            # The pinned blocks start on four-word boundaries. Each group
            # of three big-endian registers contains four packed DSP words.
            if offset % 4 or size % 12 or offset + size // 3 > xm_size:
                raise ValueError("Invalid XM range")
            for index, word in enumerate(packed_words(blob[pos:end]), offset):
                if index in xm:
                    raise ValueError("Overlapping XM")
                xm[index] = word
        elif kind not in (0xff, 0x12, 0x10, 0xf2):
            raise ValueError("Unexpected WMFW region")
        pos = end
    # Match the codec's HALO and CSPL layout before naming any words.
    if ([xm.get(i) for i in (3, 4, 9, 10, 11, 12, 13)]
            != [0x400a4, 0x1b00, 2, 0xcd, CSPL_VERSION, 0x94, YM_BASE]):
        raise ValueError("Unexpected XM layout")
    return xm


def protection_defaults(blob):
    """Decode initial X memory before startup."""
    xm = program_memory(blob, True)
    fields = {"CSPL_ENABLE": 0, "CSPL_TEMPERATURE": 4, "CAL_AMBIENT": 7,
              "BDLOG_MAX_TEMP": 0x42, "BDLOG_VMON_LOW_FLAG": 0x47,
              "ATTENUATION": 0x4a, "SPK_OUTPUT_POWER": 0x4b}
    if any(0x94 + offset not in xm for offset in fields.values()):
        raise ValueError("Missing protection XM defaults")
    return {name: xm[0x94 + offset] for name, offset in fields.items()}


def check_profiles(read):
    protection = {}
    for mode in ("prot", "cali"):
        for ext in ("wmfw", "bin"):
            data = []
            for side in "LR":
                name = f"firmware/{side}-cs35l41-dsp1-spk-{mode}.{ext}"
                blob = read(name)
                if ext == "bin":
                    check_tuning(blob, name, side, mode)
                data.append(blob)
                if mode == "prot":
                    target = f"cs35l41-dsp1-spk-prot-sony-pdx215-{side.lower()}.{ext}"
                    protection[target] = blob
            if (data[0] == data[1]) != (ext == "wmfw"):
                raise ValueError(f"Unexpected L/R pairing for {mode}.{ext}")
            if ext == "wmfw":
                if mode == "prot":
                    protection_defaults(data[0])
                else:
                    program_memory(data[0], False)
    return protection


def inspect_vendor(vendor):
    def read(name):
        path = vendor / name
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 65536:
            raise ValueError(f"Expected a local Sony firmware file: {name}")
        return path.read_bytes()

    check_profiles(read)
    print("Both CS35L41B profile pairs match the expected layout and monitor coefficients.")
    print(f"Sony SD1 nominal ranges: VMON {VMON_MV} mV, IMON {IMON_MA} mA at full scale.")
    print(f"S16 per count: {VMON_MV_PER_COUNT:.9f} mV, {IMON_MA_PER_COUNT:.9f} mA.")
    print("Speaker power limits remain unverified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vendor", type=Path, help="Local vendor directory containing firmware/")
    try:
        inspect_vendor(parser.parse_args().vendor)
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
