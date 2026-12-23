# SPDX-License-Identifier: GPL-2.0-only
"""Opt-in, fixed-level stereo playback check for a provisioned PDX215."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
import re
import struct
import subprocess
import time

CARD = "XperiaPDX215"
READY = Path("/run/pdx-speakers/ready")
RATE = 48000
SILENCE = bytes(RATE * 4 // 10)
FAULTS = ("CSPL_STATE", "CSPL_ERRORNO", "BDLOG_OVER_TEMP_COUNT",
          "BDLOG_OVER_EXC_COUNT", "BDLOG_ABNORMAL_MUTE")
METRICS = ("CSPL_TEMPERATURE", "BDLOG_MAX_TEMP", "BDLOG_MAX_EXC", "SPK_OUTPUT_POWER")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def control(name):
    key = "iface=CARD," if name == "Headphone Jack" else ""
    text = subprocess.check_output(
        ["amixer", "-c", CARD, "cget", key + "name=" + name], text=True, timeout=1)
    values = re.findall(r"^\s*: values=(\S+)$", text, re.M)
    require(len(values) == 1, f"Unreadable control {name}")
    return values[0]


def word(name):
    value = control(name)
    require(re.fullmatch(r"0x00(?:,0x[0-9a-fA-F]{2}){3}", value), f"Invalid word {name}")
    return int.from_bytes(bytes(int(b, 16) for b in value.split(",")), "big")


def expect(name, value):
    require(control(name) == value, f"Unexpected {name}")


def check_route(active):
    require(READY.is_file() and READY.stat().st_size == 0, "Missing calibration marker")
    expect("Headphone Jack", "off")
    expect("RX_CODEC_DMA_RX_0 Audio Mixer MultiMedia1", "off")
    expect("SEN_MI2S_RX Audio Mixer MultiMedia1", "on")
    for side in "LR":
        expect(side + " Protected Speaker Switch", "on")
        expect(side + " PCM Source", "1")
        expect(side + " Analog PCM Volume", "0")
        expect(side + " Digital PCM Volume", "449" if active else "0")
    lines = [s for s in Path("/proc/interrupts").read_text().splitlines() if "cs35l41" in s]
    require(len(lines) == 1, "Missing shared speaker interrupt")
    counts = re.match(r"\s*\d+:((?:\s+\d+)+)\s+\D", lines[0])
    require(counts and not any(map(int, counts[1].split())), "Check speaker interrupt history")


def sample(previous):
    check_route(True)
    rows = {}
    for side in "LR":
        prefix = side + " DSP1 Protection cd "
        beat = word(side + " DSP1 Protection 400a4 HALO_HEARTBEAT")
        require(not previous or previous[side][0] != beat, side + " heartbeat stalled")
        require(word(prefix + "CAL_SET_STATUS") == 2, side + " calibration inactive")
        for field in FAULTS:
            require(word(prefix + field) == 0, side + " " + field)
        rows[side] = (beat, *(word(prefix + f) for f in METRICS))
    return rows


def tone():
    # One second, fixed peak 4096/32768 with a 10 ms taper at each end.
    data = bytearray()
    for i in range(RATE):
        scale = 4096 * min(1, i / 480, (RATE - 1 - i) / 480)
        data.extend(struct.pack("<hh", *(round(scale * math.sin(math.tau * hz * i / RATE))
                                        for hz in (1500, 1000))))
    return [data[i:i+len(SILENCE)] for i in range(0, len(data), len(SILENCE))]


def playback(player, pool, seconds):
    blocks = tone()
    previous = None
    samples = []
    remaining = seconds * 10
    # Feed only silence until both live DSPs pass. Keep writing in 100 ms
    # blocks during reads. A missed measurement deadline aborts playback.
    for _ in range(10):
        player.stdin.write(SILENCE)
    while True:
        pending = pool.submit(sample, previous)
        start = time.monotonic()
        for block in range(20):
            if pending.done():
                pending.result()
            elif time.monotonic() - start > 1.8:
                raise RuntimeError("Slow telemetry")
            audible = previous is not None and remaining > 0
            player.stdin.write(blocks[block % 10] if audible else SILENCE)
            if audible:
                remaining -= 1
        require(pending.done(), "Missing telemetry")
        previous = pending.result()
        samples.append(previous)
        if remaining == 0:
            break
    for _ in range(5):
        player.stdin.write(SILENCE)
    return samples


def run(seconds):
    compatible = Path("/sys/firmware/devicetree/base/compatible").read_bytes()
    require(compatible.startswith(b"sony,pdx215-generic\0"), "Unexpected board")
    chips = sorted(Path("/sys/bus/i2c/drivers/cs35l41").glob("*-004[01]/power/runtime_status"))
    require(len(chips) == 2, "Expected two amplifiers")

    def idle():
        return all(p.read_text().strip() == "suspended" for p in chips)

    require(idle(), "Amplifiers busy")
    check_route(False)
    command = ["aplay", "--fatal-errors", "-q", "-D", f"hw:{CARD},0", "-t", "raw",
               "-c2", "-r48000", "-f", "S16_LE", "-d", str(seconds + 5)]
    with ThreadPoolExecutor(max_workers=1) as pool, subprocess.Popen(
            command, stdin=subprocess.PIPE) as player:
        try:
            samples = playback(player, pool, seconds)
            player.stdin.close()
            require(player.wait(timeout=3) == 0, "Playback failed")
        finally:
            if player.poll() is None:
                player.kill()
                player.wait()
    for _ in range(40):
        if idle():
            break
        time.sleep(0.25)
    require(idle(), "Amplifiers did not suspend")
    check_route(False)
    for side in "LR":
        print(side, "raw ranges")
        for i, name in enumerate(METRICS, 1):
            values = [s[side][i] for s in samples]
            print(name, min(values), max(values))
    print(seconds, "s stereo,", len(samples), "paired checks, muted and suspended")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--play", choices=(12, 120), type=int, required=True, metavar="{12,120}")
    run(parser.parse_args().play)
