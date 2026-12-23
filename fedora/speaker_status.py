#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-2.0-only
"""Read the paired PDX215 speaker DSP controls. Never open a PCM stream."""
import json
from pathlib import Path
import re
import subprocess
import sys
import time

CARD = "XperiaPDX215"
READY = Path("/run/pdx-speakers/ready")
FAULTS = ("CSPL_STATE", "CSPL_ERRORNO", "BDLOG_OVER_TEMP_COUNT",
          "BDLOG_OVER_EXC_COUNT", "BDLOG_ABNORMAL_MUTE")
METRICS = ("CSPL_TEMPERATURE", "BDLOG_MAX_TEMP", "BDLOG_MAX_EXC", "SPK_OUTPUT_POWER")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def control(name):
    key = "iface=CARD," if name == "Headphone Jack" else ""
    text = subprocess.check_output(
        ["/usr/bin/amixer", "-c", CARD, "cget", key + "name=" + name], text=True, timeout=1)
    values = re.findall(r"^\s*: values=(\S+)$", text, re.M)
    require(len(values) == 1, f"Unreadable control {name}")
    return values[0]


def word(name):
    value = control(name)
    require(re.fullmatch(r"0x00(?:,0x[0-9a-fA-F]{2}){3}", value), f"Invalid word {name}")
    return int.from_bytes(bytes(int(b, 16) for b in value.split(",")), "big")


def runtime_states():
    paths = sorted(Path("/sys/bus/i2c/drivers/cs35l41").glob("*-004[01]/power/runtime_status"))
    require(len(paths) == 2, "Expected two amplifiers")
    return [p.read_text().strip() for p in paths]


def heartbeat(side):
    return word(side + " DSP1 Protection 400a4 HALO_HEARTBEAT")


def snapshot():
    if not READY.is_file() or READY.stat().st_size:
        return {"state": "unprovisioned"}
    states = runtime_states()
    if states == ["suspended", "suspended"]:
        return {"state": "suspended"}
    require(states == ["active", "active"], "Amplifier transition")
    first = {s: heartbeat(s) for s in "LR"}
    channels = {}
    fault = False
    for side in "LR":
        prefix = side + " DSP1 Protection cd "
        flags = {name: word(prefix + name) for name in FAULTS}
        calibrated = word(prefix + "CAL_SET_STATUS") == 2
        fault |= not calibrated or any(flags.values())
        channels[side] = {"calibrated": calibrated, "events": flags,
                          "raw": {name: word(prefix + name) for name in METRICS}}
    # A cached value or a read spanning power-down must not look live.
    require(all(heartbeat(s) != first[s] for s in "LR"), "DSP heartbeat stalled")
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
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        result = {"state": "unavailable"}
    print(json.dumps(result, sort_keys=True))
    return int(result["state"] in ("fault", "unavailable"))


if __name__ == "__main__":
    sys.exit(main())
