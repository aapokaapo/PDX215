# SPDX-License-Identifier: GPL-2.0-only
"""Opt-in stereo playback checks for a provisioned PDX215."""
import argparse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext, suppress
import ctypes as ct
from hashlib import sha256
import math
import multiprocessing
import os
from pathlib import Path
import re
import resource
import signal
from statistics import median
import struct
import subprocess
import sys
from threading import Event, Lock, Thread
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fedora.speaker_status import (CARD, FAULTS, METRICS, READY, VMON_FLAG, alsa_api, dsp_words,
                                   require, runtime_states)

RATE = 48000
SILENCE = bytes(RATE * 4 // 10)
# Keep one PCM open. The first read after each change may still see queued
# samples from the preceding phase. Report the second read, two seconds in.
PHASES = ("quiet", "left", "right", "stereo", "quiet")
LEVEL_PHASES = ("quiet", "left-low", "left", "right-low", "right", "quiet")
INPUT_PEAKS = (0, 4096, 8192, 16384, 24576, 30720, 4096, 0)
VOLUME = "Protected Speaker Playback Volume"
VOLUME_PHASES = ("quiet", 20, 17, 18, 19, 20, "quiet")
TRACE_FIELDS = METRICS + (VMON_FLAG, "DIAG_F0_STATUS", "DIAG_F0",
                          "DIAG_Z_LOW_DIFF", "RTLOG_STATE")


def read_control(name):
    key = "iface=CARD," if name == "Headphone Jack" else ""
    return subprocess.check_output(
        ["/usr/bin/amixer", "-c", CARD, "cget", key + "name=" + name],
        text=True, timeout=1, env={**os.environ, "LC_ALL": "C"})


def control(name):
    text = read_control(name)
    values = re.findall(r"^\s*: values=(\S+)$", text, re.M)
    require(len(values) == 1, f"Unreadable control {name}")
    return values[0]


def expect(name, value):
    require(control(name) == value, f"Unexpected {name}")


def check_route(active, index=20, ramp=False):
    require(index in (17, 18, 19, 20), "Unexpected speaker level")
    require(READY.is_file() and READY.stat().st_size == 0, "Missing calibration marker")
    if active:
        expect(VOLUME, str(index))
    expect("Headphone Jack", "off")
    expect("RX_CODEC_DMA_RX_0 Audio Mixer MultiMedia1", "off")
    expect("SEN_MI2S_RX Audio Mixer MultiMedia1", "on")
    for side in "LR":
        expect(side + " Protected Speaker Switch", "on")
        expect(side + " PCM Source", "1")
        expect(side + " Analog PCM Volume", "18" if active else "0")
        name = side + " Digital PCM Volume"
        target = 129 + 16 * index if active else 0
        if active and ramp:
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


def trace_dsp(stop, trace, logger=None):
    # No RTLOG setup or writes. Time the pairs independently of aplay buffering.
    previous = None
    with dsp_words() as word:
        while not stop.is_set():
            start = time.monotonic()
            previous = read_pair(word, previous, TRACE_FIELDS)
            if logger is not None:
                for side in "LR":
                    low = previous[side][1 + TRACE_FIELDS.index(VMON_FLAG)]
                    require(low in (0, 1), "Invalid VMON flag")
                    previous[side] += logger(side)
            end = time.monotonic()
            require(end - start < 0.1, "Slow DSP trace read")
            trace.append((end, previous))
            stop.wait(0.1 - (end - start))


def report_vmon_changes(side, trace, values):
    """Report observed edges within one trace, never across PCM restarts."""
    require(all(v in (0, 1) for v in values), "Unexpected " + side + " " + VMON_FLAG)
    print(f"{side} VMON low first {values[0]} last {values[-1]}")
    for before, after in ((0, 1), (1, 0)):
        changes = [i for i in range(1, len(values))
                   if values[i-1] == before and values[i] == after]
        detail = ""
        if changes:
            i = changes[0]
            prev = (trace[i-1][0] - trace[0][0]) * 1000
            now = (trace[i][0] - trace[0][0]) * 1000
            detail = f", first adjacent sample times {prev:.1f}/{now:.1f} ms"
        print(f"{side} VMON low {before}->{after} observed {len(changes)}{detail}")


def report_trace(trace, windows=None, phases=PHASES):
    require(len(trace) >= 2, "Incomplete trace")
    gaps = [b[0] - a[0] for a, b in zip(trace[:-1], trace[1:], strict=True)]
    print(f"{len(trace)} DSP pairs over {trace[-1][0] - trace[0][0]:.2f} s,"
          f" median gap {median(gaps)*1000:.1f} ms, max {max(gaps)*1000:.1f} ms")
    for side in "LR":
        for i, name in enumerate(TRACE_FIELDS, 1):
            values = [pair[side][i] for _, pair in trace]
            print(side, name, "raw", min(values), max(values),
                  "nonzero", sum(v != 0 for v in values))
            if name == VMON_FLAG:
                report_vmon_changes(side, trace, values)
    if windows is None:
        return
    require(len(windows) == len(phases), "Incomplete phase timing")
    print("Host feed windows, BDLOG_VMON_LOW_FLAG nonzero / readings")
    print("Raw ranges and samples outside each channel's initial quiet range")
    flag = 1 + TRACE_FIELDS.index(VMON_FLAG)
    baseline = {}
    for index, (phase, (start, end)) in enumerate(zip(phases, windows, strict=True)):
        # A trace read takes <100 ms. Exclude reads spanning either
        # boundary. These are host observations, not DAC timestamps.
        pairs = [pair for t, pair in trace if start + 0.1 < t < end]
        require(len(pairs) >= 5, f"Insufficient trace coverage for {phase}")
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


def marker_frequencies(crossed):
    return (1000, 1500) if crossed else (1500, 1000)


ACOUSTIC_PHASES = ("quiet", ("L", 1000), ("R", 1000), ("R", 1500), ("L", 1500), "quiet")


def bin_levels(pcm, hz):
    """Median fundamental and nearby floor from five coherent 200 ms windows."""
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
    return median(markers), median(noise)


def marker_levels(raw, crossed=False):
    require(len(raw) == RATE * 4, "Incomplete stereo capture")
    pcm = struct.unpack("<96000h", raw)
    return {side: bin_levels(pcm[channel::2], hz)
            for channel, (side, hz) in enumerate(zip("LR", marker_frequencies(crossed), strict=True))}


def acoustic_levels(raw):
    require(len(raw) == RATE * 4, "Incomplete stereo capture")
    pcm = struct.unpack("<96000h", raw)
    return {(mic, hz): bin_levels(pcm[mic::2], hz)
            for mic in range(2) for hz in (1000, 1500, 2000, 3000, 4500)}


def report_acoustic(readings):
    require(len(readings) == len(ACOUSTIC_PHASES), "Incomplete acoustic comparison")
    print("speaker Hz mic fundamental_dBFS margin_dB H2_dBc H3_dBc")
    valid = set()
    for (side, hz), row in zip(ACOUSTIC_PHASES[1:-1], readings[1:-1], strict=True):
        for mic in range(2):
            def measured(freq):
                key = mic, freq
                marker, noise = row[key]
                floor = max(noise, readings[0][key][0], readings[-1][key][0], 1e-9)
                return marker, marker / floor

            base, ratio = measured(hz)
            if ratio < 2:
                print(side, hz, mic, "below margin")
                continue
            valid.add((side, hz))
            harmonics = []
            for n in (2, 3):
                value, margin = measured(n * hz)
                harmonics.append(f"{20*math.log10(value/base):.2f}" if margin >= 2 else "unresolved")
            print(side, hz, mic, f"{20*math.log10(base/32768):.2f}", f"{20*math.log10(ratio):.2f}",
                  *harmonics)
    print("Whole acoustic path. Unresolved bins are below twice the local floor.")
    require(valid == set(ACOUSTIC_PHASES[1:-1]), "Missing acoustic response")


def capture_levels(crossed=False, acoustic=False):
    check_mics()
    # Codec startup clips in the first 100 ms even in a quiet room.
    # Discard two 100 ms periods and reject clipping in the whole next second.
    raw = subprocess.check_output(
        ["arecord", "--fatal-errors", "-q", "-D", f"hw:{CARD},1", "-t", "raw",
         "-c2", "-r48000", "-f", "S16_LE", "-s", "57600"], timeout=1.65)
    check_mics()
    return acoustic_levels(raw[9600 * 4:]) if acoustic else marker_levels(raw[9600 * 4:], crossed)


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


def tone(peak=4096, *, hold=False, crossed=False):
    require(peak == 2048 or peak in INPUT_PEAKS, "Unexpected input peak")
    require(not hold or peak in (2048, 4096), "Unexpected sustained input peak")
    # One continuous phase. Two 50 ms fades keep its sum of squared
    # samples below four ordinary bursts with 10 ms fades each.
    frames, fade = (4 * RATE, RATE // 20) if hold else (RATE, RATE // 100)
    frequencies = marker_frequencies(crossed)
    data = bytearray()
    for i in range(frames):
        scale = peak * min(1, i / fade, (frames - 1 - i) / fade)
        data.extend(struct.pack("<hh", *(round(scale * math.sin(math.tau * hz * i / RATE))
                                        for hz in frequencies)))
    return [data[i:i+len(SILENCE)] for i in range(0, len(data), len(SILENCE))]


def acoustic_patterns():
    # Reuse the same held reference bytes on both speakers, one at a time.
    patterns = {"quiet": [SILENCE] * 40}
    stereo = tone(hold=True)
    for side, hz in ACOUSTIC_PHASES[1:-1]:
        src = marker_frequencies(False).index(hz)
        dst = "LR".index(side)
        blocks = []
        for block in stereo:
            data = bytearray(len(block))
            for byte in (0, 1):
                data[2*dst+byte::4] = block[2*src+byte::4]
            blocks.append(data)
        patterns[side, hz] = blocks
    return patterns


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


def locked_volume():
    return locked_element(VOLUME)


@contextmanager
def locked_element(name):
    """Use one exclusive ALSA handle for each allowed control."""
    preload = name in ("L DSP1 Preload Switch", "R DSP1 Preload Switch")
    require(preload or name == VOLUME, "Unknown speaker control")
    lib = alsa_api()
    ptr = ct.c_void_p
    def bind(name, result, *args):
        fn = getattr(lib, "snd_ctl_elem_" + name)
        fn.restype = result
        fn.argtypes = args

    bind("id_sizeof", ct.c_size_t)
    bind("info_get_id", None, ptr, ptr)
    bind("info_is_writable", ct.c_int, ptr)
    bind("info_get_min", ct.c_long, ptr)
    bind("info_get_max", ct.c_long, ptr)
    bind("lock", ct.c_int, ptr, ptr)
    bind("value_set_id", None, ptr, ptr)
    kind = "boolean" if preload else "integer"
    bind("value_get_" + kind, ct.c_int if preload else ct.c_long, ptr, ct.c_uint)
    bind("value_set_" + kind, None, ptr, ct.c_uint, ct.c_long)
    bind("write", ct.c_int, ptr, ptr)

    handle = ptr()
    info = ct.create_string_buffer(lib.snd_ctl_elem_info_sizeof())
    ident = ct.create_string_buffer(lib.snd_ctl_elem_id_sizeof())
    value = ct.create_string_buffer(lib.snd_ctl_elem_value_sizeof())

    def read():
        require(lib.snd_ctl_elem_read(handle, value) >= 0, f"Cannot read {name}")
        return getattr(lib, "snd_ctl_elem_value_get_" + kind)(value, 0)

    def write(target, authorize=None):
        require(target in ((0, 1) if preload else (0, 20, 17, 18, 19)), "Unexpected speaker level")
        getattr(lib, "snd_ctl_elem_value_set_" + kind)(value, 0, target)
        if authorize:
            authorize()
        rc = lib.snd_ctl_elem_write(handle, value)
        require(rc >= 0, f"Cannot set {name} to {target} ({rc})")
        require(read() == target, f"Cannot verify {name} {target}")

    require(lib.snd_ctl_open(ct.byref(handle), f"hw:{CARD}".encode(), 0) >= 0,
            "Cannot open speaker mixer")
    try:
        lib.snd_ctl_elem_info_set_interface(info, 2)  # SND_CTL_ELEM_IFACE_MIXER
        lib.snd_ctl_elem_info_set_name(info, name.encode())
        require(lib.snd_ctl_elem_info(handle, info) >= 0 and
                lib.snd_ctl_elem_info_get_type(info) == (1 if preload else 2) and
                lib.snd_ctl_elem_info_get_count(info) == 1 and
                lib.snd_ctl_elem_info_is_readable(info) and lib.snd_ctl_elem_info_is_writable(info) and
                (preload or (lib.snd_ctl_elem_info_get_min(info) == 0 and
                             lib.snd_ctl_elem_info_get_max(info) in (20, 43))),
                "Unexpected speaker mixer")
        lib.snd_ctl_elem_info_get_id(info, ident)
        lib.snd_ctl_elem_value_set_id(value, ident)
        require(lib.snd_ctl_elem_lock(handle, ident) >= 0, f"{name} busy")
        yield read, write
    finally:
        # The kernel releases this file's element lock on close, even on failure.
        lib.snd_ctl_close(handle)


@contextmanager
def cleanup_on_exit():
    """Unwind mixer cleanup on terminal loss or an ordinary timeout."""
    def interrupt(signum, frame):
        raise SystemExit(128 + signum)

    handlers = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGHUP, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


@contextmanager
def temporary_volume():
    expect(VOLUME, "20")
    guard = StepGuard()
    with cleanup_on_exit():
        try:
            yield guard
        finally:
            original = sys.exc_info()[1]
            guard.done.set()
            try:
                guard.restore()
            except Exception as error:
                if original is None:
                    raise
                original.add_note(f"Speaker cleanup: {error}")


def step_sample(previous, target):
    # The feeder has already committed the change. This worker only reads.
    time.sleep(1.0)
    return sample(previous, target)


class StepGuard:
    """Reject departures from silence, without assuming DSP units."""

    READ, GAP = 0.1, 0.35
    fields = ("CSPL_TEMPERATURE", "BDLOG_MAX_TEMP", "SPK_OUTPUT_POWER")

    def __init__(self):
        self.done = Event()
        self.ready = Event()
        self.sample_ready = Event()
        self.gate = Lock()
        self.owned = set()
        self.error = None
        self.read_start = None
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
                    require(value == 0 if name == "SPK_OUTPUT_POWER" else 0 < value < 0xffffff,
                            f"{side} unexpected quiet {name} {value}")
                    self.baseline[side, name] = value
                initial = self.baseline[side, name]
                require(value == initial, f"{side} {name} changed from {initial} to {value}")

    def poll(self, word):
        with self.gate:
            self.sample_ready.clear()
            self.read_start = time.monotonic()
        pair = read_pair(word, self.previous, METRICS)
        with self.gate:
            end = time.monotonic()
            require(end - self.read_start < self.READ, "Slow volume guard read")
            if self.last is not None:
                self.max_gap = max(self.max_gap, end - self.last)
                require(self.max_gap < self.GAP, "Stale volume guard")
            self.check(pair)
            self.last = end
            self.read_start = None
            self.previous = pair
            self.count += 1
            self.sample_ready.set()
        if self.count == 1:
            for side in "LR":
                print("Quiet raw", side, *(f"{k}={self.baseline[side, k]}" for k in self.fields),
                      flush=True)

    def start(self, player):
        self.player = player
        self.last = time.monotonic()
        self.reader = Thread(target=self.monitor, daemon=True)
        self.timer = Thread(target=self.watchdog, daemon=True)
        self.timer.start()
        self.reader.start()
        if not self.ready.wait(self.GAP):
            self.fail(RuntimeError("Missing initial volume guard read"))
        self.require_live()

    def fail(self, error):
        with self.gate:
            if self.error is not None:
                return
            self.error = error
            self.done.set()
            self.sample_ready.set()
        # Never wait for ALSA, the PCM writer or a log pipe to make progress.
        self.player.kill()
        self.ready.set()

    def monitor(self):
        try:
            with dsp_words() as word:
                while not self.done.is_set():
                    self.poll(word)
                    self.ready.set()
                    self.done.wait(0.1)
        except Exception as exc:
            self.fail(exc)

    def deadline(self):
        now = time.monotonic()
        if self.read_start is not None and now - self.read_start >= self.READ:
            raise RuntimeError("Slow volume guard read")
        require(now - self.last < self.GAP, "Stale volume guard")

    def watchdog(self):
        try:
            while not self.done.wait(0.005):
                with self.gate:
                    self.deadline()
        except Exception as exc:
            self.fail(exc)

    def require_live(self, transition=None):
        with self.gate:
            if self.error is not None:
                raise self.error
            require(self.ready.is_set() and not self.done.is_set(), "Inactive volume guard")
            self.deadline()
            if transition:
                # Linearize against fail() and poll() immediately before the
                # ioctl. Track both possibilities until readback succeeds.
                require(self.sample_ready.is_set(), "Incomplete guard sample")
                self.owned = set(transition)

    def change(self, old, target):
        require((old, target) in ((20, 17), (17, 18), (18, 19), (19, 20)),
                "Unexpected speaker step")
        # Only the PCM feeder writes. Re-check after every potentially slow
        # mixer lookup. No queued task can change volume after cancellation.
        require(self.sample_ready.wait(self.READ), "Missing guard sample")
        with locked_volume() as (read, write):
            require(read() == old, "Speaker volume changed externally")
            self.require_live()
            write(target, lambda: self.require_live((old, target)))
            self.owned = {target}

    def restore(self):
        if not self.owned.intersection((17, 18, 19)):
            return
        with locked_volume() as (read, write):
            try:
                current = read()
                if current not in self.owned or current in (0, 20):
                    return
                write(20)
            except Exception as error:
                # A latched amplifier fault rejects every nonzero request.
                try:
                    write(0)
                except Exception as mute_error:
                    raise RuntimeError(f"Unverified speaker state: {error}, mute failed: {mute_error}") from error
                raise RuntimeError(f"Restore failed, verified mute: {error}") from error

    def finish(self):
        self.require_live()
        self.done.set()
        self.reader.join(timeout=self.GAP)
        self.timer.join(timeout=self.GAP)
        if self.error is not None:
            raise self.error
        require(not self.reader.is_alive(), "Volume guard failed to stop")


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
        if i > 2:
            require(marker > readings[-2][side][0], side + " response stopped increasing")


def playback(player, pool, seconds, *, compare=False, readings=None, trace=None, stop=None,
             windows=None, headroom=None, guard=None, hold=False, mic_pool=None, logger=None, crossed=False, acoustic=False):
    require(not crossed or (logger is not None and headroom == 20 and trace is not None),
            "Crossed markers require the monitored sweep")
    levels = readings is not None
    require(not (levels and compare), "Conflicting test modes")
    require(not hold or compare, "Sustained tones require comparison")
    volume_steps = guard is not None
    if volume_steps:
        require(levels and trace is None and headroom is None and stop is not None,
                "Volume steps require microphones and a stop event")
        marker = tone(2048, hold=True)
        patterns = {n: marker for n in (20, 17, 18, 19)}
        patterns["quiet"] = [SILENCE] * 10
        sequence = VOLUME_PHASES
    elif acoustic:
        require(levels and trace is not None and stop is not None and headroom is None,
                "Acoustic comparison requires supervised playback")
        sequence = ACOUSTIC_PHASES
        patterns = acoustic_patterns()
    elif headroom is not None:
        require(headroom in (17, 20), "Unexpected speaker level")
        require(levels and (trace is None or logger is not None),
                "Headroom requires microphone measurements")
        patterns = {peak: tone(peak, crossed=crossed) for peak in set(INPUT_PEAKS)}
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
            guard.start(player)
        if guard and index:
            guard.require_live()
        if index == 1 and trace is not None:
            require((compare or headroom or acoustic) and stop is not None, "Trace requires comparison")
            monitor = pool.submit(trace_dsp, stop, trace, logger)
        if volume_steps and phase != "quiet" and phase != current:
            guard.change(current, phase)
            pending = pool.submit(step_sample, previous, phase)
            current = phase
        else:
            pending = pool.submit(sample, previous, current, index < 2)
        recording = None
        if levels and index and index % 2 == 0:
            recording = (mic_pool.submit(capture_levels, False, True) if acoustic else
                         (mic_pool or pool).submit(capture_levels, crossed))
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
        guard.finish()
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


def installed_tuning():
    """Pin the handset files before checking the DSP against each WMDR payload."""
    from fedora.tests.speaker_profiles import check_tuning, protection_defaults

    hashes = {"L": "a8024721cca0e67d662596e0cfc5bb7a0eb10bc5d8f2529e4a5ac4014e95bb82",
              "R": "069ffe5ea84abf135f221bcf05c660e84743a72b62d4a9fbbf3a06ab19236076"}
    profiles = {}
    for side in "LR":
        stem = Path("/usr/lib/firmware/cirrus") / f"cs35l41-dsp1-spk-prot-sony-pdx215-{side.lower()}"
        program = stem.with_suffix(".wmfw").read_bytes()
        payload = stem.with_suffix(".bin").read_bytes()
        require(sha256(program).hexdigest() ==
                "beb2cd753ac109e568f01213161ccfdab04ad527456b8ee6e2e55c80560f88ba" and
                sha256(payload).hexdigest() == hashes[side], side + " unexpected protection files")
        require(protection_defaults(program)["CAL_AMBIENT"] == 23, "Unexpected ambient default")
        profiles[side] = check_tuning(payload, stem.name, side, "prot")
    return profiles


def gain_setting(name, minimum, step, mute):
    """Read the index and its entire dB scale from the same amixer response."""
    text = read_control(name)
    rows = [line.strip() for line in text.splitlines() if line.strip()]
    info = re.fullmatch(r"; type=INTEGER,access=[a-zA-Z-]+,values=1,min=0,max=(20|43),step=0",
                        rows[1]) if len(rows) == 4 else None
    require(info and (name == VOLUME or info[1] == "20") and rows[0].endswith(f",iface=MIXER,name='{name}'") and
            rows[3] == f"| dBscale-min={minimum:.2f}dB,step={step:.2f}dB,mute={int(mute)}",
            f"Unexpected gain range or scale for {name}")
    value = re.fullmatch(r": values=([0-9]+)", rows[2])
    require(value and int(value[1]) <= int(info[1]), f"Unexpected gain index for {name}")
    index = int(value[1])
    return index, int(info[1]), None if mute and not index else minimum + step * index


def audit_gains():
    """Compare the idle mixer's configured targets with the installed WMDR metadata."""
    from fedora.tests.speaker_profiles import PROTECTION_GAIN_DB

    check_idle()
    installed_tuning()
    level, maximum, digital = gain_setting(VOLUME, -86, 2, True)
    results = []
    for side in "LR":
        index, _, analog = gain_setting(side + " Analog PCM Volume", 0.5, 1, False)
        require(index == 0, f"Unexpected {side} analog gain")
        results.append(f"{side} analog {analog:.1f} dB, protection profile {PROTECTION_GAIN_DB:.1f} dB, "
                       f"difference {analog - PROTECTION_GAIN_DB:+.1f} dB")
    check_idle()
    expect(VOLUME, str(level))
    target = "mute" if digital is None else f"{digital:.1f} dB"
    print(f"Protected level {level}/{maximum}, playback target {target}, idle output muted")
    for result in results:
        print(result)
    print("Configured gains only. Limiting and coil temperature remain unverified.")


def register_position(ranges, start, count):
    """Locate a contiguous range in the CS35L41 debugfs registers file."""
    rows = 0
    last = -4
    for line in ranges.splitlines():
        require(re.fullmatch(r"[0-9a-f]+-[0-9a-f]+", line), "Invalid regmap range")
        lo, hi = (int(value, 16) for value in line.split("-"))
        require(last < lo <= hi and not ((lo | hi) & 3), "Unexpected regmap stride or order")
        if lo <= start and start + 4 * (count - 1) <= hi:
            return (rows + (start - lo) // 4) * 18
        rows += (hi - lo) // 4 + 1
        last = hi
    raise RuntimeError("Missing contiguous tuning region")


def verify_ym(directory, expected, side):
    """Read only the volatile UNPACK24 view, including the two unpacked tail words."""
    from fedora.tests.speaker_profiles import TUNING_START

    require(len(expected) == 1470, "Invalid protection word count")
    start = 0x03400000 + 4 * TUNING_START
    pos = register_position((directory / "range").read_text(), start, len(expected))
    with (directory / "registers").open("rb", buffering=0) as registers:
        for offset in range(0, len(expected), 32):
            block = expected[offset:offset+32]
            data = os.pread(registers.fileno(), 18 * len(block), pos + 18 * offset)
            require(len(data) == 18 * len(block), side + " short DSP read")
            for index, value in enumerate(block):
                row = data[18 * index:18 * (index + 1)]
                address = start + 4 * (offset + index)
                require(row == f"{address:07x}: {value:08x}\n".encode(),
                        f"{side} invalid read or tuning mismatch at YM word {TUNING_START + offset + index}")


def amplifier_maps():
    maps = {}
    driver = Path("/sys/bus/i2c/drivers/cs35l41")
    buses = [bus for dev in driver.glob("*-0040")
             if (bus := dev.name.removesuffix("-0040")).isdigit()
             and (driver / f"{bus}-0041").is_dir()]
    require(len(buses) == 1, "Missing or ambiguous CS35L41 pair")
    for side, address in (("L", "0040"), ("R", "0041")):
        chip = f"{buses[0]}-{address}"
        node = driver / chip / "of_node"
        require((node / "sound-name-prefix").read_bytes() == side.encode() + b"\0" and
                (node / "cirrus,subsystem-id").read_bytes() == b"sony-pdx215\0",
                "Unexpected amplifier mapping")
        maps[side] = Path("/sys/kernel/debug/regmap") / chip
        require(all((maps[side] / f).is_file() for f in ("range", "registers")),
                "Missing CS35L41 debugfs registers")
        expect(side + " DSP1 Firmware", "9")
    return maps


def read_logger_words(registers, position, expected, attenuation_pos, candidate_pos):
    """Read only the three candidate XM words and CSPL attenuation."""
    data = os.pread(registers.fileno(), 36, position)
    match = re.fullmatch(rb"2800128: 00([0-9a-f]{6})\n280012c: 00([0-9a-f]{6})\n", data)
    require(match is not None, "Invalid XM logger read")
    value, reference = (int(raw, 16) for raw in match.groups())
    require(reference == expected, "XM reference differs from installed tuning")
    # ATTENUATION lacks the volatile flag. Read the hardware XM view.
    raw = os.pread(registers.fileno(), 18, attenuation_pos)
    attenuation = re.fullmatch(rb"2800378: 00([0-9a-f]{6})\n", raw)
    require(attenuation is not None, "Invalid XM attenuation read")
    raw = os.pread(registers.fileno(), 18, candidate_pos)
    candidate = re.fullmatch(rb"2800118: 00([0-9a-f]{6})\n", raw)
    require(candidate is not None, "Invalid XM candidate read")
    return int(candidate[1], 16), int(attenuation[1], 16), value, reference


@contextmanager
def logger_reader():
    # Resolve debugfs positions outside the timed DSP checks.
    profiles = installed_tuning()
    with ExitStack() as stack:
        sources = {}
        for side, directory in amplifier_maps().items():
            ranges = (directory / "range").read_text()
            position = register_position(ranges, 0x02800128, 2)
            candidate_pos = register_position(ranges, 0x02800118, 1)
            attenuation_pos = register_position(ranges, 0x02800378, 1)
            registers = stack.enter_context((directory / "registers").open("rb", buffering=0))
            sources[side] = registers, position, profiles[side][621], attenuation_pos, candidate_pos
        yield lambda side: read_logger_words(*sources[side])


def verify_idle_logger(directory, side):
    """Check actual preloaded XM before HALO starts, without a logger write."""
    from fedora.tests.speaker_profiles import CSPL_CONTROLS, XM_BASE
    ranges = (directory / "range").read_text()
    with (directory / "registers").open("rb", buffering=0) as registers:
        for field in ("CSPL_TEMPERATURE", "BDLOG_MAX_TEMP", VMON_FLAG, "SPK_OUTPUT_POWER"):
            address = 0x02800000 + 4*(XM_BASE + CSPL_CONTROLS[field][0])
            pos = register_position(ranges, address, 1)
            require(os.pread(registers.fileno(), 18, pos) == f"{address:07x}: 00000000\n".encode(),
                    f"{side} unexpected preload {field}")


def verify_preloaded():
    """Check one preloaded HALO at a time, before its program starts."""
    check_idle()
    profiles = installed_tuning()
    maps = amplifier_maps()
    with (cleanup_on_exit(), locked_element("L DSP1 Preload Switch") as left,
          locked_element("R DSP1 Preload Switch") as right):
        require(left[0]() == right[0]() == 0, "DSP already preloaded")
        try:
            for side, (_, write) in (("L", left), ("R", right)):
                try:
                    write(1)
                    verify_ym(maps[side], profiles[side], side)
                    verify_idle_logger(maps[side], side)
                finally:
                    write(0)
                print(side, "1470 tuning words matched, TEMP, MAX_TEMP, VMON_LOW and POWER zero before DSP start")
        finally:
            check_shutdown()
    print("Both preloads released, no PCM opened, suspended")


def prime_silence(lib, pcm):
    """Submit four silent periods near the Sony duration on the already prepared stereo PCM."""
    # Q6ASM requires multiples of 480 frames. Nearest to Sony 4 x 1024.
    frames = 3840
    expect(VOLUME, "20")
    lib.snd_pcm_writei.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_ulong]
    lib.snd_pcm_writei.restype = ct.c_long
    size, period = ct.c_ulong(), ct.c_ulong()
    lib.snd_pcm_get_params.argtypes = [ct.c_void_p, ct.POINTER(ct.c_ulong), ct.POINTER(ct.c_ulong)]
    require(lib.snd_pcm_get_params(pcm, ct.byref(size), ct.byref(period)) == 0,
            "Prime parameters unavailable")
    require((size.value, period.value) == (frames, 960),
            f"Unexpected prime buffer/period {size.value}/{period.value}")
    lib.snd_pcm_nonblock.argtypes = [ct.c_void_p, ct.c_int]
    lib.snd_pcm_drain.argtypes = [ct.c_void_p]
    require(lib.snd_pcm_state(pcm) == 2, "Prime requires PREPARED")
    try:
        start = time.monotonic()
        require(lib.snd_pcm_writei(pcm, bytes(frames * 4), frames) == frames,
                "Incomplete prime write")
        require(lib.snd_pcm_state(pcm) == 3, "Prime start failed")
        require(lib.snd_pcm_nonblock(pcm, 0) == 0, "Cannot enable blocking drain")
        result = lib.snd_pcm_drain(pcm)
        state = lib.snd_pcm_state(pcm)
        require(result == 0 and state == 1, f"Prime drain failed ({result}, state {state})")
        elapsed = time.monotonic() - start
    except BaseException:
        lib.snd_pcm_drop(pcm)
        raise
    check_route(False)
    print(f"Submitted {frames} silent frames, start through drain {elapsed * 1000:.1f} ms")


# Candidate runtime slots inferred from the pinned protection tuning.
# Keep these separate from CSPL-relative control addresses.
THERMAL_BASE = 0x554
GAIN_SLOTS = (50, 51, 52, 53, 54, 55)
ATTENUATION_XM = 0x02800378


def checked_gains(read_at, positions):
    """Stop a baseline probe on any departure from unity, including transient skew."""
    gains = tuple(read_at(positions[i], 0x02800000 + 4*(THERMAL_BASE+i))
                  for i in GAIN_SLOTS)
    attenuation = read_at(positions["attenuation"], ATTENUATION_XM)
    require(gains[-1] == 524288, "Unexpected S55 tuning anchor")
    observed = (*gains[:3], gains[4], attenuation)
    require(all(0 <= v <= 0x7fffff for v in observed), "Invalid gain word")
    if min(observed) != 0x7fffff:
        detail = f"S50/S51/S52/S54/ATTENUATION={observed}"
        if attenuation == 0x7fffff or min(gains[2], gains[4]) == 0x7fffff:
            raise RuntimeError("Gain paths disagree with attenuation: " + detail)
        raise RuntimeError("Reduced DSP gain and attenuation detected: " + detail)
    return (*gains, attenuation)


THERMAL_SLOTS = (3, 38, 13, 14, 15, 18, 43, 46, 44, 47, 22, 23, 47, 44, 46, 43, 41, 42, 13)


def thermal_slots(read_at, positions):
    values = {}
    out = []
    for slot in THERMAL_SLOTS:
        raw = read_at(positions[slot], 0x02800000 + 4*(THERMAL_BASE + slot))
        require(0 <= raw < 1 << 24, "Invalid runtime slot")
        value = raw if raw < 1 << 23 else raw - (1 << 24)
        if slot in (3, 38):
            require(value == (1535415 if slot == 3 else -327680), "Runtime slot anchor mismatch")
        if slot == 42:
            # CAL_R_SELECTED is handset-specific. Never publish either raw code.
            selected = read_at(positions["selected"], 0x02800278)
            require(0 < selected <= 65535 and 0 < value <= 65535, "Invalid resistance codes")
            value -= selected
        if slot in (22, 23):
            values[slot] = value
        else:
            out.append(value)
    return values[22], values[23], *out


def mapped_temperature_matches(row):
    """Bracket each candidate temperature with both stages of its input."""
    (_, _, before, temp, after, _, other, _, _, _, _, _, offset, _, _, _, _,
     x, a, y, b, b2, y2, a2, x2) = row[:25]

    def inside(value, first, last):
        return min(first, last) <= value <= max(first, last)

    def matches(value, source, source2, scaled, scaled2):
        return (inside(value + offset, 2*source, 2*source2) and
                inside(value + offset, scaled, scaled2))

    return (inside(temp, before, after), matches(temp, x, x2, a, a2),
            matches(other, y, y2, b, b2))


def thermal_drive_estimate(monitor):
    """Candidate DC response of records 7, 39, 3 and 7, in slot units."""
    # The lowpass DC gain is 456/57, cancelled by the following Q22 gain.
    return (monitor * 4404019 / (1 << 22))**2 / (1 << 19)


def report_thermal_drive(rows):
    for side in "LR":
        samples = [row for row in rows if row[0] == side]
        estimate = [thermal_drive_estimate((r[13]+r[-1])/2) for r in samples]
        control = [thermal_drive_estimate(r[14]) for r in samples]
        actual = [r[-3] for r in samples]
        delta = [r[-2] for r in samples]
        print(f"{side} S41 median {median(actual)}, nonzero {sum(v != 0 for v in actual)}/{len(actual)}, "
              f"candidate square medians S13 {median(estimate):.3f}, S14 {median(control):.3f}, "
              f"S42 minus selected {min(delta)}..{max(delta)}")
    print("Sequential muted reads. No current scale or heating inferred.")


def thermal_pair(registers, position, anchor_pos, expected, ambient_pos, slots=None):
    """Verify the live calibration default and seven unpacked tuning words."""
    def read_at(pos, address):
        row = os.pread(registers.fileno(), 18, pos)
        match = re.fullmatch(f"{address:07x}: 00([0-9a-f]{{6}})\n".encode(), row)
        require(match is not None, "Invalid thermal XM read")
        return int(match[1], 16)

    require(read_at(ambient_pos, 0x0280026c) == 23, "Unexpected live CAL_AMBIENT")
    require(len(expected) == 7, "Missing thermal tuning references")
    for i, value in enumerate(expected):
        require(read_at(anchor_pos + 18*i, 0x02801560 + 4*i) == value,
                f"Unexpected thermal tuning reference at XM {0x558+i:#x}")
    if slots is not None:
        values = thermal_slots(read_at, slots)
        if "attenuation" in slots:
            return (*values, *checked_gains(read_at, slots))
        return values
    return read_at(position, 0x028015a8), read_at(position+18, 0x028015ac)


@contextmanager
def thermal_reader(mapped=False, *, gains=False):
    profiles = installed_tuning()
    with ExitStack() as stack:
        sources = {}
        for side, directory in amplifier_maps().items():
            ranges = (directory / "range").read_text()
            slots = None
            if mapped:
                slots = {i: register_position(ranges, 0x02800000 + 4*(THERMAL_BASE+i), 1)
                         for i in set(THERMAL_SLOTS)}
                slots["selected"] = register_position(ranges, 0x02800278, 1)
                if gains:
                    for i in GAIN_SLOTS:
                        slots[i] = register_position(ranges, 0x02800000 + 4*(THERMAL_BASE+i), 1)
                    slots["attenuation"] = register_position(ranges, ATTENUATION_XM, 1)
            sources[side] = (stack.enter_context((directory / "registers").open("rb", buffering=0)),
                             register_position(ranges, 0x028015a8, 2),
                             register_position(ranges, 0x02801560, 7), profiles[side][603:622:3],
                             register_position(ranges, 0x0280026c, 1), slots)
        def read(side):
            try:
                return thermal_pair(*sources[side])
            except (OSError, RuntimeError) as error:
                raise RuntimeError(f"{side} thermal read: {error}") from error
        yield read


def thermal_trace(lib, pcm, word, reader, seconds=2):
    """Bracket each sequential XM pair with named status reads while muted."""
    previous = None
    rows = []
    origin = time.monotonic()
    fields = ("CSPL_TEMPERATURE", "BDLOG_MAX_TEMP")
    require(seconds in (2, 20), "Invalid muted duration")
    for n in range(seconds*5+1):
        deadline = origin + n*.2
        time.sleep(max(0, deadline-time.monotonic()))
        require(lib.snd_pcm_state(pcm) == 2, "PCM left PREPARED")
        previous = read_pair(word, previous, fields + (VMON_FLAG, "SPK_OUTPUT_POWER"))
        for side in "LR":
            beat, temp, peak, low, power = previous[side]
            require(low in (0, 1) and power == 0, side + " unexpected muted telemetry")
            a, b, *extra = reader(side)
            end, last = (word(side + " DSP1 Protection cd " + field) for field in fields)
            rows.append((side, n, temp, a, end, peak, b, last, low, power, beat, *extra))
        require(time.monotonic()-deadline < .1, "Late thermal sample")
        require(lib.snd_pcm_state(pcm) == 2, "PCM left PREPARED")
    check_route(False)
    return rows


def probe_startup(*, silence_ms=None, reprepare=False, prime=False, thermal=0, mapped=False):
    """Observe preparation and optionally start the same PCM with digital silence."""
    require(not mapped or thermal, "Runtime slot trace requires muted preparation")
    require(not thermal or (not prime and not reprepare and silence_ms is None), "Thermal trace needs mute")
    require(thermal in (0, 2, 20), "Invalid muted duration")
    require(not prime or (not reprepare and silence_ms is None), "Conflicting prime mode")
    require(silence_ms in (None, 500, 2000, 20000), "Unexpected preparation interval")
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
    with dsp_words() as word, (thermal_reader(mapped, gains=mapped) if thermal else nullcontext()) as reader:
        require(lib.snd_pcm_open(ct.byref(pcm), f"hw:{CARD},0".encode(),
                                 playback_stream, nonblock) == 0, "PCM open failed")
        try:
            require(lib.snd_pcm_set_params(pcm, s16_le, interleaved, 2, RATE, 0,
                                           80000 if prime else 500000) == 0,
                    "PCM preparation failed")
            if thermal:
                rows = thermal_trace(lib, pcm, word, reader, thermal)
                cycles = []
            else:
                cycles = [startup_cycle(lib, pcm, word, silence_ms, None)]
            if prime:
                prime_silence(lib, pcm)
                require(lib.snd_pcm_prepare(pcm) == 0, "PCM reprepare failed")
                cycles.append(startup_cycle(lib, pcm, word, None, cycles[0][1][-1][1]))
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
    if thermal:
        print("Both channels: live CAL_AMBIENT 23, XM 0x558..0x55e match tuning[603:622:3]")
        extra = ["S42_delta" if i == 42 else f"S{i}" for i in THERMAL_SLOTS if i not in (22, 23)] if mapped else []
        if mapped:
            extra.extend([*(f"S{i}" for i in GAIN_SLOTS), "ATTENUATION"])
        print("Side sample TEMP XM56a TEMP MAX XM56b MAX LOW POWER HEARTBEAT", *extra)
        for row in rows:
            print(*row)
        if mapped:
            report_thermal_drive([row[:-(len(GAIN_SLOTS)+1)] for row in rows])
            for side in "LR":
                hits = [mapped_temperature_matches(row) for row in rows if row[0] == side]
                counts = [sum(column) for column in zip(*hits, strict=True)]
                print(f"{side} bracket matches named/S22/S23 {counts} of {len(hits)}")
    for index, (first, trace, transition, running) in enumerate(cycles):
        call = "snd_pcm_prepare" if index else "snd_pcm_set_params"
        if reprepare or prime:
            print("Cycle", index + 1)
        for side, value, elapsed in first:
            print(side, VMON_FLAG, value, f"at {elapsed * 1000:.2f} ms after {call}")
        report_phase(trace, "PREPARED, digital mute checked")
        if silence_ms:
            print(f"Silence setup began {transition * 1000:.1f} ms after {call}")
            report_phase(running, "RUNNING, digital silence")
    print("Submitted digital silence, suspended" if silence_ms or prime else "No PCM frames submitted, suspended")


def run(seconds, *, compare=False, levels=False, trace_mode=False, headroom=None,
        volume_steps=False, hold=False, logger_mode=False, crossed=False, acoustic=False):
    if acoustic:
        require(not any((volume_steps, compare, hold, logger_mode, crossed)) and headroom is None,
                "Conflicting acoustic mode")
        levels = trace_mode = True
        installed_tuning()
    require(not crossed or (logger_mode and headroom == 20 and not compare),
            "Crossed markers require the monitored sweep")
    require(not logger_mode or (trace_mode and (compare or headroom == 20)),
            "Logger requires a level-20 trace")
    check_idle()
    if headroom is not None:
        require(headroom in (17, 20), "Unexpected speaker level")
        expect(VOLUME, str(headroom))
        print("Fixed stereo volume", headroom, flush=True)
        print("L/R marker frequencies (Hz)", *marker_frequencies(crossed), flush=True)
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
               if volume_steps or acoustic or (logger_mode and headroom) else nullcontext())
    with (logger_reader() if logger_mode else nullcontext() as logger,
          capture as mic_pool, ThreadPoolExecutor(max_workers=2 if levels or trace_mode else 1) as pool,
          locked_volume() if acoustic else nullcontext() as volume,
          subprocess.Popen(command, stdin=subprocess.PIPE) as player,
          temporary_volume() if volume_steps else nullcontext() as guard):
        try:
            if acoustic:
                require(volume[0]() == 20, "Unexpected locked level")
            samples = playback(player, pool, seconds, compare=compare, readings=readings,
                               trace=trace, stop=stop, windows=windows, headroom=headroom,
                               guard=guard, hold=hold, mic_pool=mic_pool, logger=logger, crossed=crossed, acoustic=acoustic)
            player.stdin.close()
            require(player.wait(timeout=3) == 0, "Playback failed")
        except BrokenPipeError as error:
            if guard and guard.error is not None:
                raise guard.error from error
            raise
        finally:
            stop.set()
            if guard:
                guard.done.set()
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
    elif acoustic:
        report_acoustic(readings)
    elif levels:
        report_levels(readings, samples)
    if trace_mode:
        phases = INPUT_PEAKS if headroom else ACOUSTIC_PHASES if acoustic else PHASES
        report_trace(trace, windows, phases)
        if logger_mode:
            print("XM side seconds absolute_4a absolute_4b VMON_LOW ATTENUATION absolute_46 MAX_EXC")
            for t, pair in trace:
                for side in "LR":
                    low = pair[side][1 + TRACE_FIELDS.index(VMON_FLAG)]
                    print("XM", side, f"{t-trace[0][0]:.4f}", *pair[side][-2:], low, pair[side][-3],
                          pair[side][-4], pair[side][1 + TRACE_FIELDS.index("BDLOG_MAX_EXC")])
            for phase, (begin, end) in zip(phases, windows, strict=True):
                for side in "LR":
                    values = [pair[side][-2] for t, pair in trace if begin + 0.1 < t < end]
                    print("XM range", phase, side, min(values), median(values), max(values))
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
    mode.add_argument("--prime", action="store_true",
                      help="Compare prepared DSPs before and after 3840 silent stereo frames")
    mode.add_argument("--thermal-map", type=int, nargs="?", const=2, choices=(2, 20),
                      help="Bracket muted thermal readings with signed protection runtime slots")
    mode.add_argument("--thermal-prepare", type=int, nargs="?", const=2, choices=(2, 20),
                      help="Compare candidate thermal XM words while muted without starting playback")
    mode.add_argument("--prepare", action="store_true",
                      help="Observe both DSPs for two seconds without starting playback")
    mode.add_argument("--verify-tuning", action="store_true",
                      help="Compare the preloaded Sony tuning against DSP memory via debugfs")
    mode.add_argument("--crossed-sweep", action="store_true",
                      help="Repeat the monitored sweep with L at 1000 Hz and R at 1500 Hz")
    mode.add_argument("--logger-sweep", action="store_true",
                      help="Monitor XM during the fixed level-20 input sweep with microphone checks")
    mode.add_argument("--logger-trace", action="store_true",
                      help="Run the level-20 trace with four additional read-only XM words per side")
    mode.add_argument("--gain-audit", action="store_true",
                      help="Check idle ALSA gain scales and installed protection files without playback")
    mode.add_argument("--silence", type=int, choices=(500, 2000, 20000),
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
    mode.add_argument("--acoustic", action="store_true",
                      help="Compare each speaker at 1000 and 1500 Hz with both microphones at level 20")
    mode.add_argument("--volume-steps", action="store_true",
                      help="Temporarily set stereo levels 20, 17, 18, 19 and 20 with microphone checks")
    mode.add_argument("--headroom", type=int, choices=(17, 20),
                      help="Measure the stereo input sweep with microphones at the selected existing level")
    args = parser.parse_args()
    if args.thermal_prepare or args.thermal_map:
        probe_startup(thermal=args.thermal_prepare or args.thermal_map, mapped=bool(args.thermal_map))
        sys.exit(0)
    if args.gain_audit:
        audit_gains()
        sys.exit(0)
    if args.verify_tuning:
        verify_preloaded()
        sys.exit(0)
    if args.acoustic:
        run(4 * len(ACOUSTIC_PHASES), acoustic=True)
        sys.exit(0)
    if args.volume_steps:
        run(4 * len(VOLUME_PHASES), volume_steps=True)
        sys.exit(0)
    if args.prime or args.prepare or args.silence or args.reprepare:
        probe_startup(silence_ms=2000 if args.reprepare else args.silence,
                      reprepare=args.reprepare, prime=args.prime)
        sys.exit(0)
    if args.logger_sweep or args.crossed_sweep:
        run(4 * len(INPUT_PEAKS), headroom=20, trace_mode=True, logger_mode=True,
            crossed=args.crossed_sweep)
        sys.exit(0)
    if args.headroom:
        run(4 * len(INPUT_PEAKS), headroom=args.headroom)
        sys.exit(0)
    compare = args.compare or args.trace or args.hold or args.logger_trace
    seconds = 4 * len(LEVEL_PHASES) if args.levels else 4 * len(PHASES) if compare else args.play
    run(seconds, compare=compare, levels=args.levels, trace_mode=args.trace or args.hold or args.logger_trace,
        hold=args.hold, logger_mode=args.logger_trace)
