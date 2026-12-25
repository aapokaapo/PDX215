#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-2.0-only
"""Read the paired PDX215 speaker DSP controls. Never open a PCM stream."""
from contextlib import contextmanager
import ctypes as ct
import json
from pathlib import Path
import sys
import time

CARD = "XperiaPDX215"
READY = Path("/run/pdx-speakers/ready")
EXCURSION = "BDLOG_OVER_EXC_COUNT"
FAULTS = ("CSPL_STATE", "CSPL_ERRORNO", "BDLOG_OVER_TEMP_COUNT",
          EXCURSION, "BDLOG_ABNORMAL_MUTE")
METRICS = ("CSPL_TEMPERATURE", "BDLOG_MAX_TEMP", "BDLOG_MAX_EXC", "SPK_OUTPUT_POWER")
# Observed during silence and playback. Keep separate from protection faults.
VMON_FLAG = "BDLOG_VMON_LOW_FLAG"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def alsa_api():
    """Bind only the read path. libasound owns the opaque object layouts."""
    lib = ct.CDLL("libasound.so.2")
    ptr, integer, uint = ct.c_void_p, ct.c_int, ct.c_uint

    def bind(name, result, *args):
        fn = getattr(lib, "snd_ctl_" + name)
        fn.restype = result
        fn.argtypes = args

    bind("open", integer, ct.POINTER(ptr), ct.c_char_p, integer)
    bind("close", integer, ptr)
    for obj in ("elem_info_", "elem_value_"):
        bind(obj + "sizeof", ct.c_size_t)
        bind(obj + "set_interface", None, ptr, integer)
        bind(obj + "set_name", None, ptr, ct.c_char_p)
    bind("elem_info", integer, ptr, ptr)
    bind("elem_info_get_type", integer, ptr)
    bind("elem_info_get_count", uint, ptr)
    bind("elem_info_is_readable", integer, ptr)
    bind("elem_info_is_volatile", integer, ptr)
    bind("elem_read", integer, ptr, ptr)
    bind("elem_value_get_byte", ct.c_ubyte, ptr, uint)
    return lib


@contextmanager
def dsp_words():
    """One read-only control handle per pair, never shared across threads."""
    lib = alsa_api()
    handle = ct.c_void_p()
    # ALSA control.h constants SND_CTL_READONLY, MIXER and BYTES.
    readonly, mixer, byte_type = 4, 2, 4

    def word(name):
        key = name.encode("ascii")
        require(0 < len(key) < 44 and b"\0" not in key, "Invalid ALSA name")
        info = ct.create_string_buffer(lib.snd_ctl_elem_info_sizeof())
        lib.snd_ctl_elem_info_set_interface(info, mixer)
        lib.snd_ctl_elem_info_set_name(info, key)
        require(lib.snd_ctl_elem_info(handle, info) >= 0 and
                lib.snd_ctl_elem_info_get_type(info) == byte_type and
                lib.snd_ctl_elem_info_get_count(info) == 4 and
                lib.snd_ctl_elem_info_is_readable(info) and
                lib.snd_ctl_elem_info_is_volatile(info), f"Invalid control {name}")
        value = ct.create_string_buffer(lib.snd_ctl_elem_value_sizeof())
        lib.snd_ctl_elem_value_set_interface(value, mixer)
        lib.snd_ctl_elem_value_set_name(value, key)
        require(lib.snd_ctl_elem_read(handle, value) >= 0, f"Unreadable control {name}")
        raw = bytes(lib.snd_ctl_elem_value_get_byte(value, i) for i in range(4))
        require(raw[0] == 0, f"Invalid word {name}")
        return int.from_bytes(raw, "big")

    require(lib.snd_ctl_open(ct.byref(handle), f"hw:{CARD}".encode(), readonly) >= 0,
            "Cannot open ALSA control")
    try:
        yield word
    finally:
        lib.snd_ctl_close(handle)


def runtime_states():
    paths = sorted(Path("/sys/bus/i2c/drivers/cs35l41").glob("*-004[01]/power/runtime_status"))
    require(len(paths) == 2, "Expected two amplifiers")
    return [p.read_text().strip() for p in paths]


def heartbeat(word, side):
    return word(side + " DSP1 Protection 400a4 HALO_HEARTBEAT")


def snapshot():
    if not READY.is_file() or READY.stat().st_size:
        return {"state": "unprovisioned"}
    states = runtime_states()
    if states == ["suspended", "suspended"]:
        return {"state": "suspended"}
    require(states == ["active", "active"], "Amplifier transition")
    with dsp_words() as word:
        first = {s: heartbeat(word, s) for s in "LR"}
        channels = {}
        fault = False
        for side in "LR":
            prefix = side + " DSP1 Protection cd "
            flags = {name: word(prefix + name) for name in FAULTS}
            calibrated = word(prefix + "CAL_SET_STATUS") == 2
            fault |= not calibrated or any(v for k, v in flags.items() if k != EXCURSION)
            channels[side] = {"calibrated": calibrated, "events": flags,
                              "warnings": [EXCURSION] if flags[EXCURSION] else [],
                              "raw": {name: word(prefix + name) for name in (*METRICS, VMON_FLAG)}}
        # A cached value or a read spanning power-down must not look live.
        require(all(heartbeat(word, s) != first[s] for s in "LR"), "DSP heartbeat stalled")
    require(runtime_states() == states and READY.is_file() and READY.stat().st_size == 0,
            "Amplifier state changed")
    return {"state": "fault" if fault else "running", "channels": channels}


def main():
    if len(sys.argv) != 1:
        sys.exit("Usage: pdx-speaker-status")
    try:
        # Reject a stale snapshot if ALSA stalls on successive controls.
        start = time.monotonic()
        result = snapshot()
        require(time.monotonic() - start < 2, "Slow DSP snapshot")
    except (OSError, RuntimeError, AttributeError) as error:
        print(error, file=sys.stderr)
        result = {"state": "unavailable"}
    print(json.dumps(result, sort_keys=True))
    return int(result["state"] in ("fault", "unavailable"))


if __name__ == "__main__":
    sys.exit(main())
