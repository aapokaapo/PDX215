# SPDX-License-Identifier: GPL-2.0-only
"""Finite PipeWire soak at the quiet default. Run from a trusted checkout."""
from array import array
import argparse
from contextlib import ExitStack
import math
from pathlib import Path
import pwd
import subprocess as sp
import time

from fedora.tests import speaker_playback as p

SINK = "alsa_output.platform-sound.HiFi__Speaker__sink"
BATTERY = Path("/sys/class/power_supply/qcom-battmgr-bat/temp")


def score():
    # Original eight-bar stereo miniature, 120 bpm, 16 seconds at 48 kHz.
    data = array("h")
    notes = {}
    for chord in ((62, 65, 69, 76), (60, 67, 71, 74), (65, 69, 72, 79), (64, 67, 71, 78),
                  (62, 69, 72, 77), (67, 71, 74, 81), (60, 64, 71, 79), (62, 65, 69, 76)):
        for step, index in enumerate((0, 2, 1, 3, 2, 0, 3, 1)):
            key = chord[index], chord[0], step % 2
            if key not in notes:
                buf = array("h")
                f, g = (math.tau * 440 * 2**((n-69)/12) for n in key[:2])
                for i in range(12000):
                    t = i/p.RATE
                    env = min(i/384, 1, (11999-i)/960) * math.exp(-7*t)
                    lead = int(env*(5400*math.sin(f*t)+900*math.sin(2*f*t)))
                    bass = int(env*1800*math.sin(g*t))
                    pair = (bass+lead, bass+lead//2)
                    buf.extend(pair[::-1] if key[2] else pair)
                notes[key] = buf
            data.extend(notes[key])
    return data.tobytes()


def guard(pair):
    temp = int(BATTERY.read_text())
    p.require(0 < temp < 400, "Battery outside test envelope")
    for beat, current, peak, excursion, power in pair.values():
        p.require(300000 <= current < 360448 and 300000 <= peak < 360448 and power == 0,
                  "Outside muted-reference envelope")
    return temp


def play(user, seconds, *, gain_trace=False):
    p.require(seconds in (16, 3600), "Invalid test length")
    p.require(not gain_trace or seconds == 16, "Gain trace requires the short test")
    fragment = score()
    uid = pwd.getpwnam(user).pw_uid
    p.require(uid > 0, "Use a regular PipeWire session")
    cmd = ["runuser", "-u", user, "--", "env", f"XDG_RUNTIME_DIR=/run/user/{uid}",
           f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus"]
    p.check_idle()
    p.expect(p.VOLUME, "20")
    info = sp.check_output(cmd+["wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"], text=True)
    p.require(f'node.name = "{SINK}"' in info, "Wrong output")
    with ExitStack() as stack:
        if gain_trace:
            stack.enter_context(p.cleanup_on_exit())
            read, _ = stack.enter_context(p.locked_element(p.VOLUME))
            p.require(read() == 20, "Volume changed before trace")
            trace = stack.enter_context(p.thermal_reader(mapped=True, gains=True))
            print("GAIN second side S18 S22 S50 S51 S52 S53 S54 S55 ATTENUATION", flush=True)
        proc = stack.enter_context(sp.Popen(cmd+[
            "pw-cat", "--playback", "--raw", "--rate=48000", "--channels=2",
            "-P", "{ node.dont-fallback = true node.dont-reconnect = true }",
            "--format=s16", "--target="+SINK, "-"], stdin=sp.PIPE))
        try:
            start = time.monotonic()
            previous = None
            for second in range(seconds):
                offset = second % 16 * 4 * p.RATE
                proc.stdin.write(fragment[offset:offset+4*p.RATE])
                proc.stdin.flush()
                if second % 10 == 0:
                    p.expect(p.VOLUME, "20")
                    p.expect("Headphone Jack", "off")
                if second >= 5 and second % 10 == 5:
                    p.check_route(True)
                with p.dsp_words() as word:
                    previous = p.read_pair(word, previous, p.METRICS)
                temp = guard(previous)
                if gain_trace:
                    p.require(read() == 20, "Volume changed during trace")
                    for side in "LR":
                        values = trace(side)
                        print("GAIN", second+1, side, values[7], values[0],
                              *values[-(len(p.GAIN_SLOTS)+1):], flush=True)
                elapsed = time.monotonic()-start
                p.require(second-1 < elapsed < second+4, "Playback timing drift")
                print(second+1, round(elapsed, 3), temp, *previous["L"], *previous["R"], flush=True)
            proc.stdin.close()
            p.require(proc.wait(timeout=5) == 0, "PipeWire playback failed")
        finally:
            if proc.poll() is None:
                proc.terminate()
    p.check_shutdown()
    p.expect(p.VOLUME, "20")
    print("PASS", seconds, "seconds", seconds*p.RATE, "frames", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("user")
    parser.add_argument("seconds", type=int, choices=(16, 3600))
    parser.add_argument("--gain-trace", action="store_true",
                        help="Check direct XM gains during the 16-second test (requires debugfs)")
    play(**vars(parser.parse_args()))
