# SPDX-License-Identifier: GPL-2.0-only
"""Inspect local XQ-BC52 speaker firmware offline. Never access a mixer or TA."""
import argparse
import json
import math
from pathlib import Path
import struct

# Sony XQ-BC52 nominal monitor ranges for signed 16-bit SD1 captures.
VMON_MV = 12300
IMON_MA = 2100
VMON_MV_PER_COUNT = VMON_MV / 32768
IMON_MA_PER_COUNT = IMON_MA / 32768
PROTECTION_GAIN_DB = 18.5
YM_BASE = 0x0e
TUNING_START = 116
CSPL_VERSION = 0x1d2f00
XM_BASE = 0x94
CSPL_XM_WORDS = 0x4e
# Sony CSPL algorithm (0xcd), word offsets and WMFW access flags.
# Readable = 1, writable = 2, volatile = 4. Linux restricts writes separately.
CSPL_CONTROLS = {
    "CSPL_ENABLE": (0, 3), "CSPL_STATE": (2, 5), "CSPL_ERRORNO": (3, 5),
    "CSPL_TEMPERATURE": (4, 5), "CAL_R": (6, 0), "CAL_AMBIENT": (7, 3),
    "CAL_STATUS": (8, 0), "CAL_CHECKSUM": (9, 0), "CAL_R_SELECTED": (10, 7),
    "CAL_SET_STATUS": (11, 7), "DIAG_F0": (12, 7), "DIAG_Z_LOW_DIFF": (13, 7),
    "DIAG_F0_STATUS": (14, 7), "RTLOG_STATE": (0x10, 7),
    "BDLOG_MAX_TEMP": (0x42, 7), "BDLOG_MAX_EXC": (0x43, 7),
    "BDLOG_OVER_TEMP_COUNT": (0x44, 7), "BDLOG_OVER_EXC_COUNT": (0x45, 7),
    "BDLOG_ABNORMAL_MUTE": (0x46, 7), "BDLOG_VMON_LOW_FLAG": (0x47, 7),
    "REDUCE_POWER": (0x48, 3), "ATTENUATION": (0x4a, 3), "SPK_OUTPUT_POWER": (0x4b, 5),
}
SPEAKER_ACDB = "etc/acdbdata/Sony_sagami_Speaker_cal.acdb"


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
    if (start != TUNING_START * 3 or len(packed) != (4404 if protection else 816)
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
    return (*words, *struct.unpack(">II", records[0x06]))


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
    words = check_coefficients(records, offsets, protection, side)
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
        "amplifier_gain": PROTECTION_GAIN_DB if protection else 17.5,
    }
    if not isinstance(metadata, dict) or any(metadata.get(k) != v for k, v in expected.items()):
        raise ValueError(f"Wrong speaker tuning metadata: {name}")
    return words


def wmfw_string(data, pos, width):
    """Read one length-prefixed, four-byte-aligned WMFW v3 string."""
    start = pos + width
    size = int.from_bytes(data[pos:start], "little")
    end = (start + size + 3) & ~3
    if end > len(data):
        raise ValueError("Short WMFW descriptor string")
    return data[start:start+size], end


def check_cspl_controls(data):
    """Validate the firmware's named controls independently of initial XM data."""
    name, pos = wmfw_string(data, 4, 1)
    _, pos = wmfw_string(data, pos, 2)
    if name != b"CSPL" or pos + 4 > len(data):
        raise ValueError("Unexpected CSPL algorithm descriptor")
    count, = struct.unpack_from("<I", data, pos)
    pos += 4
    seen = set()
    occupied = set()
    for _ in range(count):
        if pos + 8 > len(data):
            raise ValueError("Short CSPL control header")
        offset, memory, size = struct.unpack_from("<HHI", data, pos)
        pos += 8
        if size > len(data) - pos:
            raise ValueError("Short CSPL control body")
        body = data[pos:pos+size]
        pos += size
        label, cursor = wmfw_string(body, 0, 1)
        full_name, cursor = wmfw_string(body, cursor, 1)
        _, cursor = wmfw_string(body, cursor, 2)
        if cursor + 8 != size:
            raise ValueError("Invalid CSPL control footer")
        kind, flags, length = struct.unpack_from("<HHI", body, cursor)
        key = label.decode("ascii")
        if not key or "\0" in key or key in seen:
            raise ValueError("Invalid or duplicate CSPL control name")
        if key.startswith("BDLOG_") and key in CSPL_CONTROLS:
            expected = b"CSPL_THRESHOLDLOGGER_XM_STRUCT_" + label.removeprefix(b"BDLOG_")
            if full_name != expected:
                raise ValueError(f"Unexpected threshold logger field {key}")
        seen.add(key)
        if memory == 5:  # WMFW_ADSP2_XM, one 24-bit word per four bytes
            end = offset + length // 4
            if not length or length % 4 or end > CSPL_XM_WORDS:
                raise ValueError("Invalid CSPL XM control range")
            words = range(offset, end)
            if not occupied.isdisjoint(words):
                raise ValueError("Overlapping CSPL XM controls")
            occupied.update(words)
        if key in CSPL_CONTROLS and ((offset, flags) != CSPL_CONTROLS[key]
                                     or (memory, kind, length) != (5, 4, 4)):
            raise ValueError(f"Unexpected CSPL control layout: {key}")
    if pos != len(data) or not seen.issuperset(CSPL_CONTROLS):
        raise ValueError("Incomplete or trailing CSPL control data")


def program_memory(blob, protection):
    """Check the HALO algorithm layout before interpreting either memory."""
    if (blob[:8] != b"WMFW\x28\0\0\0" or blob[10:12] != b"\x04\x03"
            or len(blob) < 40):
        raise ValueError("Invalid WMFW header")
    sizes = struct.unpack_from("<4I", blob, 12)
    if sizes != ((0x5a4, 0x7fc, 0xf10, 0) if protection else (0x524, 0x7f8, 0xebc, 0)):
        raise ValueError("Unexpected DSP memory sizes")
    xm_size, ym_size, pm_size, _ = sizes
    # Each pinned image has one complete packed program and one packed
    # Y data region. HALO instructions are 40 bits and Y words are 24 bits.
    required = {0x10: pm_size * 5, 0x12: ym_size * 3}
    pos = 40
    xm = {}
    found_cspl = False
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
        elif kind == 0xf2:  # WMFW_ALGORITHM_DATA in both Sony programs
            if offset or size < 4:
                raise ValueError("Invalid WMFW algorithm descriptor")
            if int.from_bytes(blob[pos:pos+4], "little") == 0xcd:
                if found_cspl:
                    raise ValueError("Duplicate CSPL algorithm descriptor")
                check_cspl_controls(blob[pos:end])
                found_cspl = True
        elif kind in (0x10, 0x12):
            if offset or size != required.pop(kind, None):
                raise ValueError("Unexpected packed PM or YM region")
        elif kind != 0xff:
            raise ValueError("Unexpected WMFW region")
        pos = end
    if required:
        raise ValueError("Missing packed PM or YM region")
    # Match the codec's HALO and CSPL layout before naming any words.
    # wmfw_halo_alg_hdr stores XM base, XM size, YM base and YM size
    # after the ID and version. Word 13 is the XM size, not the YM base.
    halo_base, logger_base = (0x204, 0x154) if protection else (0x174, 0xe6)
    if ([xm.get(i) for i in range(3, 23)]
            != [0x400a4, 0x1b00, halo_base, 13, 0, 0, 2,
                0xcd, CSPL_VERSION, XM_BASE, CSPL_XM_WORDS, YM_BASE, 0x7e9,
                0xf20b, 1, logger_base, 0x8a, 0, 0, 0xbedead]):
        raise ValueError("Unexpected XM layout")
    if not found_cspl:
        raise ValueError("Missing CSPL algorithm descriptor")
    # Both Sony programs start without a device record. The protection
    # driver supplies only the three factory words and relies on ambient.
    initial = {"CSPL_ENABLE": 1, "CAL_AMBIENT": 23, "CAL_R": 0,
               "CAL_STATUS": 0, "CAL_CHECKSUM": 0, "CAL_SET_STATUS": 0}
    # Check the image before startup. The DSP can set even the low flag
    # before the first live read. Never clear a running logger here.
    initial.update({name: 0 for name in CSPL_CONTROLS if name.startswith("BDLOG_")})
    for name, value in initial.items():
        if xm.get(XM_BASE + CSPL_CONTROLS[name][0]) != value:
            raise ValueError(f"Unexpected initial CSPL field {name}")
    return xm


def protection_defaults(blob):
    """Decode initial X memory before startup."""
    xm = program_memory(blob, True)
    fields = ("CSPL_ENABLE", "CSPL_TEMPERATURE", "CAL_AMBIENT", "BDLOG_MAX_TEMP",
              "BDLOG_VMON_LOW_FLAG", "ATTENUATION", "SPK_OUTPUT_POWER")
    if any(XM_BASE + CSPL_CONTROLS[name][0] not in xm for name in fields):
        raise ValueError("Missing protection XM defaults")
    return {name: xm[XM_BASE + CSPL_CONTROLS[name][0]] for name in fields}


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


def acdb_records(data, width):
    """Map byte offsets to counted records, rejecting pointers into a record."""
    records = {}
    offset = 0
    while offset < len(data):
        if len(data) - offset < 4:
            raise ValueError("Truncated ACDB count")
        count, = struct.unpack_from("<I", data, offset)
        end = offset + 4 + count * width
        if end > len(data):
            raise ValueError("Truncated ACDB record")
        records[offset] = data[offset+4:end]
        offset = end
    return records


def speaker_acdb(blob):
    """Read the Sagami stereo volume table and list its AFE module IDs."""
    size = len(blob) - 32
    if not 0 < size <= 1024 * 1024 or blob[:32] != struct.pack(
            "<8s8x4s4xII", b"QCMSNDDB", b"AVDB", size, size):
        raise ValueError("Unexpected ACDB header")
    chunks = {}
    pos = 32
    while pos < len(blob):
        if len(blob) - pos < 12:
            raise ValueError("Truncated ACDB chunk header")
        tag, length = struct.unpack_from("<8sI", blob, pos)
        pos += 12
        if tag in chunks or pos + length > len(blob):
            raise ValueError("Duplicate or truncated ACDB chunk")
        chunks[tag] = blob[pos:pos+length]
        pos += length

    def lookup(tag, fmt):
        rows = acdb_records(chunks[tag], struct.calcsize(fmt))
        if len(rows) != 1:
            raise ValueError("Expected one ACDB lookup table")
        return struct.iter_unpack(fmt, rows[0])

    def parameters(prefix, fmt, keys):
        definitions = acdb_records(chunks[prefix+b"CDFT"], struct.calcsize(fmt))
        offsets = acdb_records(chunks[prefix+b"CDOT"], 4)
        for *key, df, do in lookup(prefix+b"LUT0", "<" + "I" * (keys + 2)):
            ids = struct.iter_unpack(fmt, definitions[df])
            refs = struct.iter_unpack("<I", offsets[do])
            values = {}
            for param, (ref,) in zip(ids, refs, strict=True):
                if param in values:
                    raise ValueError("Duplicate ACDB parameter")
                values[param] = pool[ref]
            yield key, values

    try:
        pool = acdb_records(chunks[b"DATAPOOL"], 1)
        names = [pool[ref] for device, prop, ref in lookup(b"DPROPLUT", "<III")
                 if device == 15 and prop == 0x113b8]
        if names != ["SPKR_PHONE_SPKR_STEREO".encode("utf-16le")]:
            raise ValueError("Wrong ACDB stereo device")
        if chunks[b"AFEILUT0"] != bytes(4):
            raise ValueError("Unexpected additional AFE routes")
        routes = [sorted({module for module, _ in values})
                  for (_, rx), values in parameters(b"AFE ", "<II", 2) if rx == 15]
        if len(routes) != 1 or not routes[0]:
            raise ValueError("Expected one AFE route to device 15")
        # Instance-aware AVII table. Use the complete Sony module ID.
        gains = {app: [None] * 16 for app in (69936, 69937, 69940)}
        for (device, app, index), values in parameters(b"AVII", "<III", 3):
            if device != 15:
                continue
            levels = gains[app]
            if index >= len(levels) or levels[index] is not None:
                raise ValueError("Unexpected ACDB volume index")
            if values[0x10010bfe, 0, 0x10c01] != bytes(4):
                raise ValueError("Unexpected ACDB mute control")
            value = values[0x10010bfe, 0, 0x10bff]
            if len(value) != 4 or value[2:] != bytes(2):
                raise ValueError("Invalid ACDB master gain")
            levels[index] = int.from_bytes(value[:2], "little")
        if any(None in levels for levels in gains.values()):
            raise ValueError("Incomplete stereo volume table")
    except KeyError as exc:
        raise ValueError(f"Unknown ACDB table, offset or parameter: {exc}") from exc
    return routes[0], gains


def report_acdb(blob):
    modules, gains = speaker_acdb(blob)
    print("Stereo device 15, AFE modules:", *(hex(module) for module in modules))
    print("Sony AVII master gain in dB by database index 0..15 (Q13 interpretation)")
    for app, levels in gains.items():
        print(app, *("mute" if not gain else f"{20 * math.log10(gain / 8192):.1f}" for gain in levels))
    print("These are Android DSP parameters. They do not measure electrical power.")


def inspect_vendor(vendor, *, acdb=False):
    def read(name):
        path = vendor / name
        limit = 1024 * 1024 if name == SPEAKER_ACDB else 65536
        if not path.is_file() or path.is_symlink() or path.stat().st_size > limit:
            raise ValueError(f"Expected a local Sony firmware file: {name}")
        return path.read_bytes()

    check_profiles(read)
    if acdb:
        report_acdb(read(SPEAKER_ACDB))
    print("Both CS35L41B profile pairs match the expected layout and monitor coefficients.")
    print(f"Verified {len(CSPL_CONTROLS)} CSPL controls, including volatile temperature and power.")
    print(f"Sony SD1 nominal ranges: VMON {VMON_MV} mV, IMON {IMON_MA} mA at full scale.")
    print(f"S16 per count: {VMON_MV_PER_COUNT:.9f} mV, {IMON_MA_PER_COUNT:.9f} mA.")
    print("Speaker power limits remain unverified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vendor", type=Path, help="Local vendor directory containing firmware/")
    parser.add_argument("--acdb", action="store_true", help="Inspect the optional Sagami speaker ACDB")
    args = parser.parse_args()
    try:
        inspect_vendor(args.vendor, acdb=args.acdb)
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
