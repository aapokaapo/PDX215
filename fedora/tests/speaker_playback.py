# SPDX-License-Identifier: GPL-2.0-only
"""Opt-in stereo playback checks for a provisioned PDX215."""
import argparse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager, nullcontext, suppress
import ctypes as ct
import math
import multiprocessing
from pathlib import Path
import re
import resource
import signal
from statistics import median
import struct
import subprocess
import sys
from threading import Event
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fedora.speaker_status import (CARD, FAULTS, METRICS, READY, VMON_FLAG, dsp_words,
                                   require, runtime_states)

RATE = 48000
SILENCE = bytes(RATE * 4 // 10)
# Keep one PCM open. The first read after each change may still see queued
# samples from the preceding phase. Report the second read, two seconds in.
PHASES = ("quiet", "left", "right", "stereo", "quiet")
LEVEL_PHASES = ("quiet", "left-low", "left", "right-low", "right", "quiet")
INPUT_PEAKS = (0, 4096, 8192, 16384, 24576, 30720, 4096, 0)
VOLUME = "Protected Speaker Playback Volume"
VOLUME_PHASES = ("quiet", 20, 21, 22, 23, 20, "quiet")
TRACE_FIELDS = METRICS + (VMON_FLAG, "DIAG_F0_STATUS", "DIAG_F0",
                          "DIAG_Z_LOW_DIFF", "RTLOG_STATE")


def control(name):
    key = "iface=CARD," if name == "Headphone Jack" else ""
    text = subprocess.check_output(
        ["/usr/bin/amixer", "-c", CARD, "cget", key + "name=" + name], text=True, timeout=1)
    values = re.findall(r"^\s*: values=(\S+)$", text, re.M)
    require(len(values) == 1, f"Unreadable control {name}")
    return values[0]


def expect(name, value):
    require(control(name) == value, f"Unexpected {name}")


def check_route(active, index=20, ramp=False):
    require(index in (17, 20, 21, 22, 23), "Unexpected speaker level")
    require(READY.is_file() and READY.stat().st_size == 0, "Missing calibration marker")
    if active:
        expect(VOLUME, str(index))
    expect("Headphone Jack", "off")
    expect("RX_CODEC_DMA_RX_0 Audio Mixer MultiMedia1", "off")
    expect("SEN_MI2S_RX Audio Mixer MultiMedia1", "on")
    for side in "LR":
        expect(side + " Protected Speaker Switch", "on")
        expect(side + " PCM Source", "1")
        expect(side + " Analog PCM Volume", "0")
        name = side + " Digital PCM Volume"
        target = 129 + 16 * index if active else 0
        if active and ramp and side == "L":
            raw = control(name)
            require(raw.isdecimal() and target - 96 <= int(raw) <= target, "Unexpected " + name)
        else:
            expect(name, str(target))
    lines = [s for s in Path("/proc/interrupts").read_text().splitlines() if "cs35l41" in s]
    require(len(lines) == 1, "Missing shared speaker interrupt")
    counts = re.match(r"\s*\d+:((?:\s+\d+)+)\s+\D", lines[0])
    require(counts and not any(map(int, counts[1].split())), "Check speaker interrupt history")


def read_pair(word, previous, fields):
    rows = {}
    for side in "LR":
        prefix = side + " DSP1 Protection cd "
        beat = word(side + " DSP1 Protection 400a4 HALO_HEARTBEAT")
        require(not previous or previous[side][0] != beat, side + " heartbeat stalled")
        require(word(prefix + "CAL_SET_STATUS") == 2, side + " calibration inactive")
        for field in FAULTS:
            require(word(prefix + field) == 0, side + " " + field)
        rows[side] = (beat, *(word(prefix + f) for f in fields))
    return rows


def sample(previous, index=20, ramp=False):
    check_route(True, index, ramp)
    with dsp_words() as word:
        return read_pair(word, previous, METRICS)


def trace_dsp(stop, trace):
    # No RTLOG setup or writes. Time the pairs independently of aplay buffering.
    previous = None
    with dsp_words() as word:
        while not stop.is_set():
            start = time.monotonic()
            previous = read_pair(word, previous, TRACE_FIELDS)
            end = time.monotonic()
            require(end - start < 0.1, "Slow DSP trace read")
            trace.append((end, previous))
            stop.wait(0.1 - (end - start))


def report_trace(trace, windows=None):
    require(len(trace) >= 2, "Incomplete trace")
    gaps = [b[0] - a[0] for a, b in zip(trace[:-1], trace[1:], strict=True)]
    print(f"{len(trace)} DSP pairs over {trace[-1][0] - trace[0][0]:.2f} s,"
          f" median gap {median(gaps)*1000:.1f} ms, max {max(gaps)*1000:.1f} ms")
    for side in "LR":
        for i, name in enumerate(TRACE_FIELDS, 1):
            values = [pair[side][i] for _, pair in trace]
            print(side, name, "raw", min(values), max(values),
                  "nonzero", sum(v != 0 for v in values))
    if windows is None:
        return
    require(len(windows) == len(PHASES), "Incomplete phase timing")
    print("Host feed windows, BDLOG_VMON_LOW_FLAG nonzero / readings")
    print("Raw ranges and samples outside each channel's initial quiet range")
    flag = 1 + TRACE_FIELDS.index(VMON_FLAG)
    baseline = {}
    for index, (phase, (start, end)) in enumerate(zip(PHASES, windows, strict=True)):
        # A trace read takes <100 ms. Exclude reads spanning either
        # boundary. These are host observations, not DAC timestamps.
        pairs = [pair for t, pair in trace if start + 0.1 < t < end]
        require(len(pairs) >= 5, "Insufficient trace coverage for " + phase)
        for side in "LR":
            count = sum(pair[side][flag] != 0 for pair in pairs)
            print(phase, side, f"{count}/{len(pairs)}")
            for name in ("CSPL_TEMPERATURE", "BDLOG_MAX_TEMP", "SPK_OUTPUT_POWER"):
                field = 1 + TRACE_FIELDS.index(name)
                values = [pair[side][field] for pair in pairs]
                limits = min(values), max(values)
                low, high = baseline.setdefault((side, name), limits)
                outside = sum(v < low or v > high for v in values)
                print(index, phase, side, name, *limits, "outside", f"{outside}/{len(values)}")
    print("The low-voltage flag alone cannot establish a fault or validate temperature.")
    print("Unchanged samples do not rule out changes below DSP resolution or between reads.")


def check_mics():
    expect("MultiMedia2 Mixer TX_CODEC_DMA_TX_3", "on")
    expect("MultiMedia2 Mixer TX_CODEC_DMA_TX_0", "off")
    for channel, mux, gain in ((0, 4, 84), (1, 1, 79)):
        expect(f"TX DMIC MUX{channel}", str(mux))
        expect(f"TX_DEC{channel} Volume", str(gain))
        expect(f"TX_AIF1_CAP Mixer DEC{channel}", "on")


def marker_levels(raw):
    """Keep only median marker and nearby noise amplitudes from five 200 ms windows."""
    require(len(raw) == RATE * 4, "Incomplete stereo capture")
    result = {}
    for channel, (side, hz) in enumerate((("L", 1500), ("R", 1000))):
        pcm = struct.unpack("<96000h", raw)[channel::2]
        require(max(map(abs, pcm)) < 32767, "Clipped microphone input")
        # All five bins are multiples of 50 Hz. Fold ten 20 ms periods
        # before projecting so the result remains coherent over 200 ms.
        markers, noise = [], []
        for start in range(0, RATE, 9600):
            window = pcm[start:start + 9600]
            folded = [sum(window[i::960]) for i in range(960)]
            bins = []
            for f in (hz, hz - 100, hz - 50, hz + 50, hz + 100):
                w = math.tau * f / RATE
                x = sum(v * math.cos(w * i) for i, v in enumerate(folded))
                y = sum(v * math.sin(w * i) for i, v in enumerate(folded))
                bins.append(math.hypot(x, y) / 4800)
            markers.append(bins[0])
            noise.append(max(bins[1:]))
        result[side] = median(markers), median(noise)
    return result


def capture_levels():
    check_mics()
    # Codec startup clips in the first 100 ms even in a quiet room.
    # Discard two 100 ms periods and reject clipping in the whole next second.
    raw = subprocess.check_output(
        ["arecord", "--fatal-errors", "-q", "-D", f"hw:{CARD},1", "-t", "raw",
         "-c2", "-r48000", "-f", "S16_LE", "-s", "57600"], timeout=1.65)
    check_mics()
    return marker_levels(raw[9600 * 4:])


def report_levels(readings, samples):
    require(len(readings) == len(LEVEL_PHASES) and len(samples) == 1 + 2 * len(readings),
            "Incomplete level comparison")
    exc = 1 + METRICS.index("BDLOG_MAX_EXC")
    for side, index in (("L", 1), ("R", 3)):
        low, high = readings[index][side], readings[index + 1][side]
        floor = max(readings[0][side][0], readings[-1][side][0], low[1], high[1], 1e-9)
        require(min(low[0], high[0]) >= 2 * floor, side + " marker too close to noise")
        change = 20 * math.log10(high[0] / low[0])
        margin = 20 * math.log10(min(low[0], high[0]) / floor)
        peaks = [samples[2 * (i + 1)][side][exc] for i in (0, index, index + 1)]
        print(side, f"microphone change {change:+.2f} dB, minimum margin {margin:.2f} dB,"
              f" raw excursion peaks {peaks}")
        require(peaks[0] < peaks[1] < peaks[2], side + " excursion did not follow steps")
        require(change > 0, side + " acoustic response did not increase")


def tone(peak=4096, *, hold=False):
    require(peak == 2048 or peak in INPUT_PEAKS, "Unexpected input peak")
    require(not hold or peak in (2048, 4096), "Unexpected sustained input peak")
    # One continuous phase. Two 50 ms fades keep its sum of squared
    # samples below four ordinary bursts with 10 ms fades each.
    frames, fade = (4 * RATE, RATE // 20) if hold else (RATE, RATE // 100)
    data = bytearray()
    for i in range(frames):
        scale = peak * min(1, i / fade, (frames - 1 - i) / fade)
        data.extend(struct.pack("<hh", *(round(scale * math.sin(math.tau * hz * i / RATE))
                                        for hz in (1500, 1000))))
    return [data[i:i+len(SILENCE)] for i in range(0, len(data), len(SILENCE))]


def stimulus(levels=False, *, hold=False):
    stereo = tone(hold=hold)
    patterns = {"quiet": [SILENCE] * len(stereo), "stereo": stereo}
    for channel, name in enumerate(("left", "right")):
        blocks = []
        for block in stereo:
            samples = bytearray(len(block))
            for byte in (2 * channel, 2 * channel + 1):
                samples[byte::4] = block[byte::4]
            blocks.append(samples)
        patterns[name] = blocks
        if levels:
            patterns[name + "-low"] = [
                struct.pack("<9600h", *(round(v / 2) for v in struct.unpack("<9600h", b)))
                for b in blocks]
    return patterns


def set_volume(index):
    require(index in (20, 21, 22, 23), "Unexpected speaker level")
    subprocess.run(["/usr/bin/amixer", "-q", "-c", CARD, "cset", "name=" + VOLUME, str(index)],
                   check=True, timeout=1)
    expect(VOLUME, str(index))


@contextmanager
def temporary_volume():
    """Keep the original quiet level on failure. Respect a manual mute."""
    expect(VOLUME, "20")

    def interrupt(signum, frame):
        raise SystemExit(128 + signum)

    handlers = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGHUP, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
        if control(VOLUME) in ("21", "22", "23"):
            set_volume(20)


def step_sample(previous, old, target):
    expect(VOLUME, str(old))
    set_volume(target)
    # Allow for one 100 ms protection poll before checking both chips.
    time.sleep(0.25)
    return sample(previous, target)


class StepGuard:
    """Reject departures from silence, without assuming DSP units."""

    fields = ("CSPL_TEMPERATURE", "BDLOG_MAX_TEMP", "SPK_OUTPUT_POWER")

    def __init__(self):
        self.baseline = {}
        self.previous = None
        self.last = None
        self.count = 0
        self.max_gap = 0

    def check(self, pair):
        for side in "LR":
            for name in self.fields:
                value = pair[side][1 + METRICS.index(name)]
                if not self.previous:
                    # The stock profile reports positive temperature words
                    # and zero power in settled silence. Never learn a load.
                    require(value == 0 if name == "SPK_OUTPUT_POWER" else value > 0,
                            f"{side} unexpected quiet {name} {value}")
                    self.baseline[side, name] = value
                initial = self.baseline[side, name]
                require(value == initial, f"{side} {name} changed from {initial} to {value}")

    def poll(self, word):
        start = time.monotonic()
        pair = read_pair(word, self.previous, METRICS)
        end = time.monotonic()
        require(end - start < 0.1, f"Slow volume guard read ({(end-start)*1000:.1f} ms)")
        if self.last is not None:
            self.max_gap = max(self.max_gap, end - self.last)
            require(self.max_gap < 0.35, "Stale volume guard")
        self.check(pair)
        self.last = end
        self.previous = pair
        self.count += 1
        if self.count == 1:
            for side in "LR":
                print("Quiet raw", side, *(f"{k}={self.baseline[side, k]}" for k in self.fields),
                      flush=True)

    def start(self, pool, stop, player):
        with dsp_words() as word:
            self.poll(word)
        self.worker = pool.submit(self.monitor, stop, player)

    def monitor(self, stop, player):
        # A pipe write can block while aplay waits for buffer space.
        # Stop the PCM even if the feeder cannot check our future yet.
        try:
            with dsp_words() as word:
                while not stop.wait(0.1):
                    self.poll(word)
        except Exception as exc:
            print("Stopping playback:", exc, file=sys.stderr, flush=True)
            player.kill()
            raise

    def require_live(self):
        if self.worker.done():
            self.worker.result()
            raise RuntimeError("Volume guard stopped early")
        require(time.monotonic() - self.last < 0.35, "Stale volume guard")


def check_step(readings):
    """Check both microphones before authorizing another volume increase."""
    i = len(readings) - 1
    index = VOLUME_PHASES[i]
    for side in "LR":
        marker, noise = readings[-1][side]
        if index == "quiet":
            require(readings[1][side][0] >= 2 * marker, side + " high final noise floor")
            continue
        floor = max(readings[0][side][0], noise, 1e-9)
        require(marker >= 2 * floor, side + " marker too close to noise")
        delta = 20 * math.log10(marker / readings[1][side][0])
        print(side, "level", index, f"change {delta:+.2f} dB, margin {20 * math.log10(marker / floor):.2f} dB",
              flush=True)
        require(abs(delta - 2 * (index - 20)) <= 1.5, side + " unexpected volume response")
        if index > 20:
            require(marker > readings[-2][side][0], side + " response stopped increasing")


def playback(player, pool, seconds, *, compare=False, readings=None, trace=None, stop=None,
             windows=None, headroom=None, volume_steps=False, hold=False, mic_pool=None):
    levels = readings is not None
    require(not (levels and compare), "Conflicting test modes")
    require(not hold or compare, "Sustained tones require comparison")
    guard = StepGuard() if volume_steps else None
    if volume_steps:
        require(levels and trace is None and headroom is None and stop is not None,
                "Volume steps require microphones and a stop event")
        marker = tone(2048, hold=True)
        patterns = {n: marker for n in (20, 21, 22, 23)}
        patterns["quiet"] = [SILENCE] * 10
        sequence = VOLUME_PHASES
    elif headroom is not None:
        require(headroom in (17, 20), "Unexpected speaker level")
        require(levels and trace is None, "Headroom requires microphone measurements")
        patterns = {peak: tone(peak) for peak in set(INPUT_PEAKS)}
        patterns["quiet"] = patterns[0]
        sequence = INPUT_PEAKS
    else:
        patterns = stimulus(levels, hold=hold)
        sequence = LEVEL_PHASES if levels else PHASES if compare else ()
    phases = [phase for phase in sequence for _ in range(2)] if sequence else ["stereo"] * (seconds // 2)
    require(len(phases) * 2 == seconds, "Invalid stimulus duration")
    previous = None
    samples = []
    monitor = None
    # Feed only silence until both live DSPs pass. Keep writing in 100 ms
    # blocks during reads. A missed measurement deadline aborts playback.
    for _ in range(10):
        player.stdin.write(SILENCE)
    current = headroom or 20
    for index, phase in enumerate(["quiet", *phases]):
        # Start in the initial quiet phase after PCM startup. Check again
        # before queuing any mixer change, even at a phase boundary.
        if guard and index == 1:
            guard.start(pool, stop, player)
        if guard and index:
            guard.require_live()
        if index == 1 and trace is not None:
            require(compare and stop is not None, "Trace requires comparison")
            monitor = pool.submit(trace_dsp, stop, trace)
        if volume_steps and phase != "quiet" and phase != current:
            pending = pool.submit(step_sample, previous, current, phase)
            current = phase
        else:
            pending = pool.submit(sample, previous, current, index < 2)
        recording = None
        if levels and index and index % 2 == 0:
            recording = (mic_pool or pool).submit(capture_levels)
        check_pending = guard is not None and index > 0
        start = time.monotonic()
        pattern = patterns[phase]
        # Each four-second phase spans two consecutive telemetry intervals.
        first = 20 if index and index % 2 == 0 else 0
        for block in range(20):
            if guard and index and block:
                guard.require_live()
            if monitor is not None:
                if monitor.done():
                    monitor.result()
                    raise RuntimeError("DSP trace stopped early")
                if trace:
                    require(time.monotonic() - trace[-1][0] < 0.5, "Stale DSP trace")
                else:
                    require(index == 1 and time.monotonic() - start < 0.5, "Missing DSP trace")
            if pending.done():
                result = pending.result()
                if check_pending:
                    guard.check(result)
                    check_pending = False
            elif time.monotonic() - start > 1.8:
                raise RuntimeError("Slow telemetry")
            if recording and recording.done():
                recording.result()
            player.stdin.write(pattern[(first + block) % len(pattern)])
        require(pending.done(), "Missing telemetry")
        if windows is not None and index and index % 2 == 0:
            # Second half of each four-second phase, after queued audio.
            windows.append((start, time.monotonic()))
        previous = pending.result()
        if check_pending:
            guard.check(previous)
        samples.append(previous)
        if recording:
            require(recording.done(), "Slow microphone capture")
            readings.append(recording.result())
            if guard:
                guard.require_live()
                print("Volume guard", phase, guard.count, "pairs, max gap",
                      round(guard.max_gap * 1000, 1), "ms", flush=True)
            if volume_steps and len(readings) > 1:
                check_step(readings)
            if headroom and phase:
                # Reject an unreliable step before sending the next louder one.
                for side in "LR":
                    marker, noise = readings[-1][side]
                    floor = max(noise, readings[0][side][0], 1e-9)
                    require(marker >= 2 * floor, side + " marker too close to noise")
                    prior = INPUT_PEAKS[len(readings) - 2]
                    if phase > prior > 0 and INPUT_PEAKS[len(readings)] > phase:
                        require(marker > readings[-2][side][0], side + " response stopped increasing")
    if guard:
        stop.set()
        guard.worker.result(timeout=1)
    if monitor is not None:
        stop.set()
        monitor.result(timeout=1)
        require(trace and trace[-1][0] - trace[0][0] >= seconds - 1, "Short DSP trace")
    for _ in range(5):
        player.stdin.write(SILENCE)
    return samples


def report_headroom(readings, samples):
    require(len(readings) == len(INPUT_PEAKS) and len(samples) == 1 + 2 * len(readings),
            "Incomplete input sweep")
    print("channel peak input_dB measured_dB difference_dB margin_dB mic_dBFS raw_excursion")
    exc = 1 + METRICS.index("BDLOG_MAX_EXC")
    for side in "LR":
        ref = readings[1][side][0]
        floor = max(readings[0][side][0], readings[-1][side][0], 1e-9)
        require(ref >= 2 * floor, side + " unreliable reference")
        for i, peak in enumerate(INPUT_PEAKS):
            if not peak:
                continue
            marker, noise = readings[i][side]
            require(marker >= 2 * max(floor, noise), side + " marker too close to noise")
            expected = 20 * math.log10(peak / INPUT_PEAKS[1])
            measured = 20 * math.log10(marker / ref)
            margin = 20 * math.log10(marker / max(noise, floor))
            print(side, peak, f"{expected:.2f} {measured:.2f} {measured - expected:+.2f} "
                  f"{margin:.2f} {20 * math.log10(marker / 32768):.2f}", samples[2 * (i + 1)][side][exc])
        last = INPUT_PEAKS.index(max(INPUT_PEAKS))
        rise = 20 * math.log10(INPUT_PEAKS[last] / INPUT_PEAKS[last - 1])
        change = 20 * math.log10(readings[last][side][0] / readings[last - 1][side][0])
        print(side, f"last input step {rise:+.2f} dB, microphone {change:+.2f} dB")
    print("Relative response only. No absolute SPL, power or thermal rating.")


def report_comparison(samples):
    require(len(samples) == 1 + 2 * len(PHASES), "Incomplete comparison")
    print("phase channel", *METRICS)
    for phase, pair in zip(PHASES, samples[2::2], strict=True):
        for side in "LR":
            print(phase, side, *pair[side][1:])
    for side in "LR":
        for i, name in enumerate(METRICS, 1):
            if len({s[side][i] for s in samples}) == 1:
                print(side, name, "constant across all checks")
    print("Raw DSP words only. A zero power field does not establish zero output.")
    # A running maximum can retain an earlier peak. Check each channel
    # only at its first stimulus, never require it to drop in silence.
    exc = 1 + METRICS.index("BDLOG_MAX_EXC")
    quiet, left, right, _, _ = samples[2::2]
    require(left["L"][exc] > quiet["L"][exc], "No left excursion response")
    require(left["R"][exc] == quiet["R"][exc], "Right peak changed during left stimulus")
    require(right["R"][exc] > left["R"][exc], "No right excursion response")
    print("Both excursion peaks responded in the expected order")


def check_idle():
    compatible = Path("/sys/firmware/devicetree/base/compatible").read_bytes()
    require(compatible.startswith(b"sony,pdx215-generic\0"), "Unexpected board")
    require(runtime_states() == ["suspended", "suspended"], "Amplifiers busy")
    check_route(False)


def check_shutdown():
    for _ in range(40):
        if runtime_states() == ["suspended", "suspended"]:
            break
        time.sleep(0.25)
    require(runtime_states() == ["suspended", "suspended"], "Amplifiers did not suspend")
    check_route(False)


def silence_writer(lib, pcm):
    """Prime the hardware with zeros and refill only the available frames."""
    frames = ct.c_ulong
    lib.snd_pcm_get_params.argtypes = [ct.c_void_p, ct.POINTER(frames), ct.POINTER(frames)]
    lib.snd_pcm_avail_update.argtypes = [ct.c_void_p]
    lib.snd_pcm_avail_update.restype = ct.c_long
    lib.snd_pcm_writei.argtypes = [ct.c_void_p, ct.c_void_p, frames]
    lib.snd_pcm_writei.restype = ct.c_long
    size, period = frames(), frames()
    require(lib.snd_pcm_get_params(pcm, ct.byref(size), ct.byref(period)) == 0 and
            RATE // 3 <= size.value <= RATE and 0 < period.value <= size.value // 2,
            "Unexpected PCM buffer")
    zeros = bytes(size.value * 4)

    def write(count):
        require(0 <= count <= size.value, "Invalid PCM availability")
        if count:
            require(lib.snd_pcm_writei(pcm, zeros, count) == count, "Incomplete silence write")

    write(size.value)
    return lambda: write(lib.snd_pcm_avail_update(pcm))


def sample_phase(lib, pcm, word, origin, previous=None, refill=None, *, duration_ms=2000):
    state, name = (3, "RUNNING") if refill else (2, "PREPARED")
    trace = []
    for index in range(1 + duration_ms // 100):
        if index:
            time.sleep(max(0, origin + index * 0.1 - time.monotonic()))
        require(lib.snd_pcm_state(pcm) == state, "PCM left " + name)
        if index and refill:
            refill()
        start = time.monotonic()
        require(start - origin - index * 0.1 < 0.1, "Late DSP sample")
        previous = read_pair(word, previous, TRACE_FIELDS)
        end = time.monotonic()
        require(end - start < 0.1, "Slow DSP read")
        require(lib.snd_pcm_state(pcm) == state, "PCM left " + name)
        trace.append((end - origin, previous))
    if refill:
        check_route(True, ramp=True)
    else:
        check_route(False)
    require(lib.snd_pcm_state(pcm) == state, "PCM left " + name)
    return trace


def report_phase(trace, label):
    print(label)
    report_trace(trace)
    flag = 1 + TRACE_FIELDS.index(VMON_FLAG)
    temp = 1 + TRACE_FIELDS.index("CSPL_TEMPERATURE")
    print("ms from phase start, VMON low L R, raw temperature L R, heartbeat L R")
    for elapsed, pair in trace:
        print(f"{elapsed * 1000:.1f}", *(pair[s][i] for i in (flag, temp, 0) for s in "LR"))


def startup_cycle(lib, pcm, word, silence_ms, previous):
    origin = time.monotonic()
    require(lib.snd_pcm_state(pcm) == 2, "PCM left PREPARED")
    # Read the two flags before the longer protection snapshots.
    first = []
    for side in "LR":
        value = word(side + " DSP1 Protection cd " + VMON_FLAG)
        first.append((side, value, time.monotonic() - origin))
    trace = sample_phase(lib, pcm, word, origin, previous, duration_ms=silence_ms or 2000)
    if not silence_ms:
        return first, trace, None, None
    transition = time.monotonic() - origin
    try:
        refill = silence_writer(lib, pcm)
        running = sample_phase(lib, pcm, word, time.monotonic(), trace[-1][1], refill)
    finally:
        dropped = lib.snd_pcm_drop(pcm)
    require(dropped == 0 and lib.snd_pcm_state(pcm) == 1, "PCM drop failed")
    check_route(False)
    return first, trace, transition, running


def probe_startup(*, silence_ms=None, reprepare=False):
    """Observe preparation and optionally start the same PCM with digital silence."""
    require(silence_ms in (None, 500, 2000), "Unexpected preparation interval")
    require(not reprepare or silence_ms == 2000, "Reprepare requires two seconds of silence")
    check_idle()
    lib = ct.CDLL("libasound.so.2")
    ptr, integer, uint = ct.c_void_p, ct.c_int, ct.c_uint
    lib.snd_pcm_open.argtypes = [ct.POINTER(ptr), ct.c_char_p, integer, integer]
    lib.snd_pcm_set_params.argtypes = [ptr, integer, integer, uint, uint, integer, uint]
    lib.snd_pcm_state.argtypes = [ptr]
    lib.snd_pcm_close.argtypes = [ptr]
    lib.snd_pcm_drop.argtypes = [ptr]
    lib.snd_pcm_prepare.argtypes = [ptr]
    # ALSA pcm.h constants. Open the playback endpoint without waiting for clients.
    playback_stream, nonblock, s16_le, interleaved = 0, 1, 2, 3
    pcm = ptr()
    with dsp_words() as word:
        require(lib.snd_pcm_open(ct.byref(pcm), f"hw:{CARD},0".encode(),
                                 playback_stream, nonblock) == 0, "PCM open failed")
        try:
            require(lib.snd_pcm_set_params(pcm, s16_le, interleaved, 2, RATE, 0, 500000) == 0,
                    "PCM preparation failed")
            cycles = [startup_cycle(lib, pcm, word, silence_ms, None)]
            if reprepare:
                for _ in range(2):
                    _, _, _, running = cycles[-1]
                    previous = running[-1][1]
                    require(lib.snd_pcm_prepare(pcm) == 0, "PCM reprepare failed")
                    cycles.append(startup_cycle(lib, pcm, word, silence_ms, previous))
        finally:
            result = lib.snd_pcm_close(pcm)
    require(result == 0, "PCM close failed")
    check_shutdown()
    for index, (first, trace, transition, running) in enumerate(cycles):
        call = "snd_pcm_prepare" if index else "snd_pcm_set_params"
        if reprepare:
            print("Cycle", index + 1)
        for side, value, elapsed in first:
            print(side, VMON_FLAG, value, f"at {elapsed * 1000:.2f} ms after {call}")
        report_phase(trace, "PREPARED, digital mute checked")
        if silence_ms:
            print(f"Silence setup began {transition * 1000:.1f} ms after {call}")
            report_phase(running, "RUNNING, digital silence")
    print("Submitted digital silence, suspended" if silence_ms else "No PCM frames submitted, suspended")


def run(seconds, *, compare=False, levels=False, trace_mode=False, headroom=None,
        volume_steps=False, hold=False):
    check_idle()
    if headroom is not None:
        require(headroom in (17, 20), "Unexpected speaker level")
        expect(VOLUME, str(headroom))
        print("Fixed stereo volume", headroom, flush=True)
        levels = True
    else:
        expect(VOLUME, "20")
    levels = levels or volume_steps
    readings = [] if levels else None
    trace = [] if trace_mode else None
    windows = [] if trace_mode else None
    stop = Event()
    if levels:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        check_mics()
    command = ["aplay", "--fatal-errors", "-q", "-D", f"hw:{CARD},0", "-t", "raw",
               "-c2", "-r48000", "-f", "S16_LE", "-d", str(seconds + 5)]
    # Keep microphone analysis off the DSP reader's Python interpreter.
    # Only the marker amplitudes leave the child. Never fork a live PCM.
    capture = (ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
               if volume_steps else nullcontext())
    with capture as mic_pool, ThreadPoolExecutor(max_workers=2 if levels or trace_mode else 1) as pool, \
            subprocess.Popen(command, stdin=subprocess.PIPE) as player:
        try:
            samples = playback(player, pool, seconds, compare=compare, readings=readings,
                               trace=trace, stop=stop, windows=windows, headroom=headroom,
                               volume_steps=volume_steps, hold=hold, mic_pool=mic_pool)
            player.stdin.close()
            require(player.wait(timeout=3) == 0, "Playback failed")
        finally:
            stop.set()
            if player.poll() is None:
                player.kill()
                player.wait()
            with suppress(BrokenPipeError):
                player.stdin.close()
    check_shutdown()
    if compare:
        report_comparison(samples)
    if volume_steps:
        expect(VOLUME, "20")
    elif headroom:
        report_headroom(readings, samples)
    elif levels:
        report_levels(readings, samples)
    if trace_mode:
        report_trace(trace, windows)
    for side in "LR":
        print(side, "raw ranges")
        for i, name in enumerate(METRICS, 1):
            values = [s[side][i] for s in samples]
            print(name, min(values), max(values))
    print(seconds, "s comparison," if compare or levels else "s stereo,",
          len(samples), "paired checks, muted and suspended")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true",
                      help="Observe both DSPs for two seconds without starting playback")
    mode.add_argument("--silence", type=int, choices=(500, 2000), metavar="{500,2000}",
                      help="Observe preparation for the selected milliseconds, then play two seconds of zeros")
    mode.add_argument("--reprepare", action="store_true",
                      help="Repeat the two-second preparation and silence cycle three times on one PCM")
    mode.add_argument("--play", choices=(12, 120), type=int, metavar="{12,120}")
    mode.add_argument("--compare", action="store_true",
                      help="Compare quiet, left, right, stereo and quiet in one stream")
    mode.add_argument("--trace", action="store_true",
                      help="Run the same comparison with additional read-only DSP samples at 10 Hz")
    mode.add_argument("--hold", action="store_true",
                      help="Trace four-second continuous tones at level 20 with S16 peak 4096")
    mode.add_argument("--levels", action="store_true",
                      help="Use internal microphones for six 1.2-second relative level checks")
    mode.add_argument("--volume-steps", action="store_true",
                      help="Temporarily set stereo levels 20–23 and back to 20 with microphone checks")
    mode.add_argument("--headroom", type=int, choices=(17, 20),
                      help="Measure the stereo input sweep with microphones at the selected existing level")
    args = parser.parse_args()
    if args.volume_steps:
        with temporary_volume():
            run(4 * len(VOLUME_PHASES), volume_steps=True)
        sys.exit(0)
    if args.prepare or args.silence or args.reprepare:
        probe_startup(silence_ms=2000 if args.reprepare else args.silence, reprepare=args.reprepare)
        sys.exit(0)
    if args.headroom:
        run(4 * len(INPUT_PEAKS), headroom=args.headroom)
        sys.exit(0)
    compare = args.compare or args.trace or args.hold
    seconds = 4 * len(LEVEL_PHASES) if args.levels else 4 * len(PHASES) if compare else args.play
    run(seconds, compare=compare, levels=args.levels, trace_mode=args.trace or args.hold,
        hold=args.hold)
