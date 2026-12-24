# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic HALO records only. No Sony images or handset data required."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from fedora.tests.speaker_profiles import (SPEAKER_ACDB, check_profiles, check_tuning,
                                           inspect_vendor, program_memory, protection_defaults,
                                           speaker_acdb)


def acdb_fixture(**changes):
    pool = bytearray()

    def store(data):
        offset = len(pool)
        pool.extend(struct.pack("<I", len(data)) + data)
        return offset

    def table(*rows):
        return struct.pack("<I", len(rows)) + b"".join(struct.pack("<" + "I"*len(row), *row)
                                                     for row in rows)

    device = store("SPKR_PHONE_SPKR_STEREO".encode("utf-16le"))
    mute = store(bytes(4))
    high = store(struct.pack("<I", 8192))
    low = store(struct.pack("<I", 4096))
    defs = table((0x10010bfe, 0, 0x10c01), (0x10010bfe, 0, 0x10bff))
    first = table((mute,), (high,))
    rows = [(15, app, index, 0, 0 if index < 8 else len(first))
            for app in (69936, 69937, 69940) for index in reversed(range(16))]
    chunks = {"DATAPOOL": bytes(pool), "DPROPLUT": table((15, 0x113b8, device)),
              "AFEILUT0": table(), "AFE LUT0": table((11, 15, 0, 0)),
              "AFE CDFT": table((0x10202, 0x10203)), "AFE CDOT": table((mute,)),
              "AVIICDFT": defs, "AVIICDOT": first + table((mute,), (low,)),
              "AVIILUT0": table(*rows)}
    chunks.update(changes)
    body = b"".join(struct.pack("<8sI", name.encode(), len(data)) + data
                    for name, data in chunks.items())
    return struct.pack("<8s8x4s4xII", b"QCMSNDDB", b"AVDB", len(body), len(body)) + body


class SpeakerDatabase(unittest.TestCase):
    def test_gain_rows_follow_database_index(self):
        modules, gains = speaker_acdb(acdb_fixture())
        self.assertEqual(modules, [0x10202])
        self.assertEqual(gains, {app: [8192]*8 + [4096]*8 for app in (69936, 69937, 69940)})

    def test_reject_broken_tables(self):
        blob = acdb_fixture()
        row = struct.pack("<5I", 15, 69936, 15, 0, 12)
        self.assertIn(row, blob)
        for bad in (blob[:-1], blob.replace(b"AVII", b"BAD!"),
                    blob.replace(b"AVIICDOT", b"AVIICDFT"),
                    blob.replace(row, struct.pack("<5I", 15, 69936, 14, 0, 12)),
                    blob.replace(row, struct.pack("<5I", 15, 69936, 15, 0, 4)),
                    blob.replace(row, struct.pack("<5I", 15, 69936, 15, 0, 0xffffffff)),
                    acdb_fixture(AVIILUT0=bytes(4)), acdb_fixture(AVIICDFT=bytes(4)),
                    acdb_fixture(AVIICDOT=b"\xff"*4), acdb_fixture(DATAPOOL=b"x"),
                    acdb_fixture(DPROPLUT=bytes(4)), acdb_fixture(AFEILUT0=bytes(8))):
            with self.assertRaises(ValueError):
                speaker_acdb(bad)


def pack_words(words):
    packed = b"".join(w.to_bytes(3, "little") for w in words)
    return b"".join(packed[i:i+4][::-1] for i in range(0, len(packed), 4))


def control(name, offset, flags, memory=5, kind=4, length=4):
    def field(text, width=1):
        data = len(text).to_bytes(width, "little") + text
        return data + bytes(-len(data) % 4)

    full = b"CSPL_THRESHOLDLOGGER_XM_STRUCT_" + name[6:] if name.startswith(b"BDLOG_") else b"test." + name
    body = (field(name) + field(full) + field(b"description", 2)
            + struct.pack("<HHI", kind, flags, length))
    return struct.pack("<HHI", offset, memory, len(body)) + body


def descriptor(*extra):
    records = [control(name, offset, flags) for name, offset, flags in (
        (b"CSPL_ENABLE", 0, 3), (b"CSPL_STATE", 2, 5), (b"CSPL_ERRORNO", 3, 5),
        (b"CSPL_TEMPERATURE", 4, 5), (b"CAL_R", 6, 0), (b"CAL_AMBIENT", 7, 3),
        (b"CAL_STATUS", 8, 0), (b"CAL_CHECKSUM", 9, 0), (b"CAL_R_SELECTED", 10, 7),
        (b"CAL_SET_STATUS", 11, 7), (b"DIAG_F0", 12, 7), (b"DIAG_Z_LOW_DIFF", 13, 7),
        (b"DIAG_F0_STATUS", 14, 7), (b"RTLOG_STATE", 16, 7),
        (b"BDLOG_MAX_TEMP", 66, 7), (b"BDLOG_MAX_EXC", 67, 7),
        (b"BDLOG_OVER_TEMP_COUNT", 68, 7), (b"BDLOG_OVER_EXC_COUNT", 69, 7),
        (b"BDLOG_ABNORMAL_MUTE", 70, 7), (b"BDLOG_VMON_LOW_FLAG", 71, 7),
        (b"REDUCE_POWER", 72, 3), (b"ATTENUATION", 74, 3), (b"SPK_OUTPUT_POWER", 75, 5))]
    records.extend(extra)
    data = (struct.pack("<I", 0xcd) + b"\x04CSPL\0\0\0" + bytes(4)
            + struct.pack("<I", len(records)) + b"".join(records))
    return struct.pack("<II", 0xf2000000, len(data)) + data


def program(prot, change=None):
    sizes = (0x5a4, 0x7fc, 0xf10) if prot else (0x524, 0x7f8, 0xebc)
    header = struct.pack("<4sIHHIII", b"WMFW", 40, 0x300, 0x304, *sizes) + bytes(16)

    def block(offset, words):
        data = pack_words(words)
        return struct.pack("<II", 0x11000000 + offset, len(data)) + data

    layout = block(0, [0, 0, 0, 0x400a4, 0x1b00, 0x204 if prot else 0x174, 13, 0, 0, 2,
                       0xcd, 0x1d2f00, 0x94, 0x4e, 0x0e, 0x7e9,
                       0xf20b, 1, 0x154 if prot else 0xe6, 0x8a, 0, 0, 0xbedead, 0])
    for tag, size in ((0x10000000, sizes[2]*5), (0x12000000, sizes[1]*3)):
        layout += struct.pack("<II", tag, size) + bytes(size)
    layout += descriptor()
    words = [1, 0, 0, 0, 0x50102, 0, 0, 23, 0, 0, 0, 0]
    if change is not None:
        words[change] ^= 1
    first = block(0x94, words)
    last = block(0xd4, [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0x7fffff, 0x123456])
    return header, layout, first, last, block


def coefficients(prot, left=True):
    words = [0] * (1468 if prot else 272)
    words[0], words[3] = len(words) + 2, 1236
    words[9:11] = [48000, 32]
    if prot:
        words[603] = 0xaed5 if left else 0x98fa
        words[598:601] = [32, 3, 0x176db7]
        words[643:647] = [7, 6, 8, 0x433333]
        words[1014:1018] = [7, 6, 10, 0x433333]
        words[1042:1046] = [7, 9, 11, 0x626666]
        words[1070] = 0x2edb6d
    else:
        words[263] = 0x2527 if left else 0x2279
        words[48:51] = [32, 1, 0x176db7]
    return words


def record(kind, data, alg=0, prot=True):
    offset = {0x12: 308, 6: 6280 if prot else 1496}.get(kind, 0)
    header = struct.pack("<HH4I", offset, kind, alg, 0x1d2f0000 if alg else 0, 0, len(data))
    return header + data + bytes(-len(data) % 4)


def unpacked_tail(prot, left):
    values = (0x800000, 0x7fffff) if prot else (0x7fffff, 0x800000)
    return struct.pack(">II", 0x80000 if prot else 3, values[0 if left else 1])


def fixture(name):
    prot = "-prot." in name
    if name.endswith(".wmfw"):
        return b"".join(program(prot)[:4])
    side = "Left" if "/L-" in name else "Right"
    profile = "Prot&Act_Final" if prot else "Calibration"
    path = f"PDX-215_PVT\\Tuning{side}\\{side}_{profile}_18pt5.bin"
    meta = json.dumps({
        "client_tuning_name": f"PDX-215_{side}_{profile}",
        "platform": "halo", "sample_rate": 48000, "amplifier_model": "CS35L41B",
        "amplifier_gain": 18.5 if prot else 17.5,
        "signal_chain": "Enhance Protect Lite Mono" if prot else "Calibration",
    }).encode()
    header = struct.pack("<4sIII", b"WMDR", 16, 0x01001b00, 0x04030000)
    packed = pack_words(coefficients(prot, side == "Left"))
    tail = unpacked_tail(prot, side == "Left")
    return (header + record(0xfe00, path.encode())
            + record(0x12, packed, 0xcd) + record(6, tail, 0xcd, prot)
            + record(0xfc00, meta + b"\0"))


class SpeakerProfiles(unittest.TestCase):
    def test_halo_algorithm_memory_layout(self):
        for prot in (True, False):
            image = b"".join(program(prot)[:4])
            self.assertEqual(program_memory(image, prot)[14], 14)
            for index in range(3, 23):
                # First region starts at byte 48. Mutate each base and size
                # independently, including the formerly ignored YM fields.
                bad = bytearray(image)
                byte = 3 * index
                bad[48 + (byte ^ 3)] ^= 1
                with self.assertRaisesRegex(ValueError, "XM layout"):
                    program_memory(bytes(bad), prot)

    def test_packed_program_and_data_regions(self):
        for prot in (True, False):
            image = b"".join(program(prot)[:4])
            for tag, size, other in ((0x10000000, 19280, 18860), (0x12000000, 6132, 6120)):
                if not prot:
                    size, other = other, size
                region = struct.pack("<II", tag, size) + bytes(size)
                for bad in (b"", region*2, struct.pack("<II", tag+1, size)+bytes(size),
                            struct.pack("<II", tag, other)+bytes(other)):
                    with self.assertRaisesRegex(ValueError, "PM or YM"):
                        program_memory(image.replace(region, bad), prot)
            for offset in (20, 24):
                broken = bytearray(image)
                broken[offset] ^= 1
                with self.assertRaisesRegex(ValueError, "memory sizes"):
                    program_memory(broken, prot)

    def test_packed_payload_and_unpacked_tail_are_contiguous(self):
        for mode, count in (("prot", 1470), ("cali", 274)):
            for side in "LR":
                name = f"firmware/{side}-cs35l41-dsp1-spk-{mode}.bin"
                words = check_tuning(fixture(name), name, side, mode)
                self.assertEqual(len(words), count)
                self.assertEqual(words[:-2], tuple(coefficients(mode == "prot", side == "L")))
                self.assertEqual(words[-2:], struct.unpack(">II", unpacked_tail(mode == "prot", side == "L")))

    def test_calibration_control_layout(self):
        for prot in (False, True):
            image = b"".join(program(prot)[:4])
            for bad in (b"", descriptor()*2, descriptor(control(b"outside", 78, 3)),
                        descriptor().replace(control(b"CAL_R", 6, 0), control(b"CAL_R", 6, 3)),
                        descriptor().replace(b"CAL_STATUS", b"CAL_RESULT"),
                        descriptor().replace(control(b"CAL_CHECKSUM", 9, 0), control(b"CAL_CHECKSUM", 8, 0))):
                with self.assertRaises(ValueError):
                    program_memory(image.replace(descriptor(), bad), prot)

    def test_control_metadata_independent_of_initial_values(self):
        image = b"".join(program(True)[:4])
        meta = descriptor()
        base = image.replace(meta, b"")
        self.assertEqual(protection_defaults(base + descriptor(
            control(b"YM", 0, 3, memory=6), control(b"buffer", 20, 5, length=120))),
            protection_defaults(image))
        name = b"CSPL_TEMPERATURE"
        temp = control(name, 4, 5)
        for bad in (b"", meta * 2, meta[:-1], meta + b"x",
                    meta.replace(b"CSPL", b"Cspl", 1),
                    meta.replace(b"SPK_OUTPUT_POWER", b"SPK_OUTPUT_OTHER"),
                    meta.replace(b"\x10CSPL_TEMPERATURE", b"\xffCSPL_TEMPERATURE"),
                    meta.replace(b"\x0b\0description", b"\xff\xffdescription", 1),
                    descriptor(control(name, 55, 5)), descriptor(control(b"alias", 3, 5)),
                    descriptor(control(b"buffer", 18, 5, length=200)),
                    descriptor(control(b"buffer", 18, 5, length=3)),
                    descriptor(control(b"buffer", 0x510, 5))):
            with self.assertRaises(ValueError):
                protection_defaults(base + bad)
        for changed in (control(name, 5, 5), control(name, 4, 3), control(name, 4, 5, memory=6),
                        control(name, 4, 5, kind=5), control(name, 4, 5, length=8)):
            with self.assertRaisesRegex(ValueError, "Unexpected CSPL control layout"):
                protection_defaults(image.replace(temp, changed))

    def test_initial_calibration_fields(self):
        for prot in (True, False):
            for offset, field in ((0, "CSPL_ENABLE"), (6, "CAL_R"), (7, "CAL_AMBIENT"),
                                  (8, "CAL_STATUS"), (9, "CAL_CHECKSUM"), (11, "CAL_SET_STATUS")):
                with self.subTest(prot=prot, field=field), self.assertRaisesRegex(ValueError, field):
                    program_memory(b"".join(program(prot, offset)[:4]), prot)

    def test_threshold_logger_identity_and_startup(self):
        for prot in (True, False):
            header, layout, first, last, block = program(prot)
            prefix = header + layout + first
            for index, field in enumerate(("MAX_TEMP", "MAX_EXC", "OVER_TEMP_COUNT",
                                           "OVER_EXC_COUNT", "ABNORMAL_MUTE", "VMON_LOW_FLAG")):
                with self.subTest(prot=prot, field=field):
                    full = b"CSPL_THRESHOLDLOGGER_XM_STRUCT_" + field.encode()
                    with self.assertRaisesRegex(ValueError, "threshold logger"):
                        program_memory(prefix.replace(full, full[:-1] + b"?") + last, prot)
                    words = [0]*12
                    words[2 + index] = 1
                    with self.assertRaisesRegex(ValueError, "initial CSPL field BDLOG_" + field):
                        program_memory(prefix + block(0xd4, words), prot)

    def test_packed_protection_defaults(self):
        header, layout, first, last, block = program(True)
        image = header + layout + first + last
        self.assertEqual(protection_defaults(image), {
            "CSPL_ENABLE": 1, "CSPL_TEMPERATURE": 0x50102, "CAL_AMBIENT": 23,
            "BDLOG_MAX_TEMP": 0, "BDLOG_VMON_LOW_FLAG": 0,
            "ATTENUATION": 0x7fffff, "SPK_OUTPUT_POWER": 0x123456})
        for bad in (image[:-1], image + b"x", image + last, header + layout + first,
                    header + first + last, image + block(1, [0]*4),
                    image + block(0x5a4, [0]*4), image + block(0x10, [0]*3),
                    image + struct.pack("<II", 0x05000000, 4) + bytes(4)):
            with self.assertRaises(ValueError):
                protection_defaults(bad)

    def test_only_channel_specific_protection(self):
        profiles = check_profiles(fixture)
        expected = {
            f"cs35l41-dsp1-spk-prot-sony-pdx215-{side.lower()}.{extension}":
                fixture(f"firmware/{side}-cs35l41-dsp1-spk-prot.{extension}")
            for side in "LR" for extension in ("bin", "wmfw")
        }
        self.assertEqual(profiles, expected)

    def test_incomplete_or_wrong_pair(self):
        for read in (lambda n: fixture(n)[:16],
                     lambda n: fixture(n.replace("/R-", "/L-")),
                     lambda n: fixture(n).replace(b"WMDR", b"FAIL"),
                     lambda n: fixture(n).replace(b"\4", b"\2")):
            with self.subTest(read=read), self.assertRaises(ValueError):
                check_profiles(read)

    def test_swapped_coefficients(self):
        def swapped(name):
            return fixture(name.translate(str.maketrans("LR", "RL")))

        with self.assertRaisesRegex(ValueError, "Wrong speaker tuning"):
            check_profiles(swapped)

    def test_bad_tuning_records(self):
        for mode in ("prot", "cali"):
            target = f"firmware/L-cs35l41-dsp1-spk-{mode}.bin"
            blob = fixture(target)
            gain = b"18.5" if mode == "prot" else b"17.5"
            for bad in (blob[:-1], blob[:29], blob + record(0xfc00, b"{}"),
                        blob.replace(record(6, unpacked_tail(mode == "prot", True), 0xcd, mode == "prot"),
                                     record(6, bytes(4), 0xcd, mode == "prot")),
                        blob[:32] + b"\xff" * 4 + blob[36:],
                        blob.replace(b"\xcd\0\0\0", b"\xcc\0\0\0"),
                        blob.replace(b"PDX-215_Left", b"PDX-215_Rght"),
                        blob.replace(b"TuningLeft", b"TuningRght"),
                        blob.replace(b"48000", b"44100"), blob.replace(gain, b"16.5"),
                        blob.replace(b"CS35L41B", b"CS35L40B"), blob.replace(b"{", b"!"),
                        blob.replace(b"signal_chain", b"sample_rate ")):
                with self.subTest(mode=mode, size=len(bad)), self.assertRaises(ValueError):
                    check_profiles(lambda n, bad=bad, target=target: bad if n == target else fixture(n))

    def test_duplicate_metadata_key(self):
        target = "firmware/R-cs35l41-dsp1-spk-prot.bin"
        blob = fixture(target)
        prefix = blob[:blob.rindex(b"\x00\x00\x00\xfc")]
        bad = prefix + record(0xfc00, b'{"sample_rate":44100,"sample_rate":48000}\0')
        with self.assertRaisesRegex(ValueError, "Duplicate tuning metadata"):
            check_profiles(lambda n, bad=bad, target=target: bad if n == target else fixture(n))

    def test_monitor_words_and_channel_payload(self):
        for mode, indices in (("prot", (0, 3, 9, 600, 603, 646, 1017, 1045, 1070)),
                              ("cali", (0, 3, 10, 50, 263))):
            target = f"firmware/L-cs35l41-dsp1-spk-{mode}.bin"
            original = fixture(target)
            words = coefficients(mode == "prot")
            for index in indices:
                changed = words.copy()
                changed[index] ^= 1
                bad = original.replace(pack_words(words), pack_words(changed))
                with self.subTest(mode=mode, index=index), self.assertRaises(ValueError):
                    check_profiles(lambda n, bad=bad, target=target: bad if n == target else fixture(n))

    def test_ym_offsets_and_version(self):
        for mode in ("prot", "cali"):
            target = f"firmware/L-cs35l41-dsp1-spk-{mode}.bin"
            blob = fixture(target)
            packed = blob.index(struct.pack("<HH", 308, 0x12))
            tail = blob.index(struct.pack("<HH", 6280 if mode == "prot" else 1496, 6))
            for pos in (8, packed, packed + 8, tail, tail + 12, tail + 20, tail + 23, tail + 24, tail + 27):
                bad = bytearray(blob)
                bad[pos] ^= 4
                with self.subTest(mode=mode, pos=pos), self.assertRaises(ValueError):
                    check_profiles(lambda n, bad=bad, target=target: bytes(bad) if n == target else fixture(n))

    def test_vendor_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "firmware").mkdir()
            for mode in ("prot", "cali"):
                for side in "LR":
                    for ext in ("wmfw", "bin"):
                        name = f"firmware/{side}-cs35l41-dsp1-spk-{mode}.{ext}"
                        (root / name).write_bytes(fixture(name))
            with contextlib.redirect_stdout(io.StringIO()) as output:
                inspect_vendor(root)
            self.assertIn("VMON 12300 mV, IMON 2100 mA", output.getvalue())
            self.assertIn("0.375366211 mV, 0.064086914 mA", output.getvalue())
            self.assertIn("Speaker power limits remain unverified", output.getvalue())
            with self.assertRaises(ValueError):
                inspect_vendor(root, acdb=True)
            db = root / SPEAKER_ACDB
            db.parent.mkdir(parents=True)
            db.write_bytes(acdb_fixture())
            with contextlib.redirect_stdout(io.StringIO()) as output:
                inspect_vendor(root, acdb=True)
            self.assertIn("69936 " + "0.0 " * 8 + "-6.0", output.getvalue())
            path = root / "firmware/L-cs35l41-dsp1-spk-cali.wmfw"
            path.unlink()
            with self.assertRaises(ValueError):
                inspect_vendor(root)
            path.symlink_to("R-cs35l41-dsp1-spk-cali.wmfw")
            with self.assertRaises(ValueError):
                inspect_vendor(root)
