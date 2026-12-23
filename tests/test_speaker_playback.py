# SPDX-License-Identifier: GPL-2.0-only
"""Host checks. Never open a PCM or mixer."""
from concurrent.futures import Future
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import struct
import unittest
from unittest.mock import patch

from fedora import speaker_status as status
from fedora.tests import speaker_playback as probe


class Player:
    def __init__(self):
        self.stdin = BytesIO()


class Immediate:
    def submit(self, fn, *args):
        future = Future()
        try:
            future.set_result(fn(*args))
        except RuntimeError as err:
            future.set_exception(err)
        return future


class TestSpeakerPlayback(unittest.TestCase):
    @patch.object(probe, "dsp_words")
    def test_trace_fields(self, words):
        stop = probe.Event()
        ticks = iter((1, 1, 2, 2))
        def read(name):
            if name.endswith("HALO_HEARTBEAT"):
                return next(ticks)
            if name.endswith("CAL_SET_STATUS"):
                return 2
            if name.endswith("SPK_OUTPUT_POWER"):
                return 5
            return 0
        words.return_value.__enter__.return_value.side_effect = read
        trace = []
        with patch.object(stop, "wait", side_effect=lambda delay: stop.set() if len(trace)==2 else None), \
                patch.object(probe.time, "monotonic", side_effect=[0, .01, .1, .11]):
            probe.trace_dsp(stop, trace)
        words.assert_called_once()
        self.assertEqual(len(trace), 2)
        with redirect_stdout(StringIO()) as result:
            probe.report_trace(trace)
        self.assertIn("median gap 100.0 ms", result.getvalue())
        self.assertIn("R SPK_OUTPUT_POWER raw 5 5 nonzero 2", result.getvalue())
        self.assertIn("L DIAG_Z_LOW_DIFF raw 0 0 nonzero 0", result.getvalue())

    def test_trace_feedback_windows(self):
        windows = [(2 + i * 4, 4 + i * 4) for i in range(len(probe.PHASES))]
        def pair(low):
            return {side: (1, *(int(field == "BDLOG_VMON_LOW_FLAG" and side in low)
                                for field in probe.TRACE_FIELDS)) for side in "LR"}
        trace = []
        for (start, end), low in zip(windows, ("LR", "R", "L", "", "LR"), strict=True):
            trace.append((start + .05, pair("LR")))
            trace.extend((start + i / 10, pair(low)) for i in range(2, 20))
            trace.append((end, pair("LR")))
        with redirect_stdout(StringIO()) as result:
            probe.report_trace(trace, windows)
        lines = result.getvalue().splitlines()
        self.assertEqual(lines.count("quiet L 18/18"), 2)
        for line in ("left L 0/18", "left R 18/18", "right R 0/18", "stereo L 0/18"):
            self.assertIn(line, lines)
        with redirect_stdout(StringIO()), self.assertRaisesRegex(RuntimeError, "coverage"):
            probe.report_trace(trace[:-16], windows)
        with redirect_stdout(StringIO()), self.assertRaisesRegex(RuntimeError, "timing"):
            probe.report_trace(trace, windows[:-1])

    @patch.object(probe, "dsp_words")
    def test_trace_fails_closed(self, words):
        trace = []
        word = words.return_value.__enter__.return_value
        word.side_effect = lambda name: 2 if name.endswith("CAL_SET_STATUS") else int(
            name.startswith("R ") and name.endswith("BDLOG_OVER_TEMP_COUNT"))
        with self.assertRaisesRegex(RuntimeError, "R BDLOG_OVER_TEMP_COUNT"):
            probe.trace_dsp(probe.Event(), trace)
        self.assertEqual(trace, [])
        word.side_effect = lambda name: 2 if name.endswith("CAL_SET_STATUS") else 0
        with patch.object(probe.time, "monotonic", side_effect=[1, 1.2]), \
                self.assertRaisesRegex(RuntimeError, "Slow DSP trace"):
            probe.trace_dsp(probe.Event(), trace)
        self.assertFalse(trace)

    def test_trace_failure_stops_stream_before_tones(self):
        player = Player()
        with patch.object(probe, "sample", return_value={"L": (1,), "R": (2,)}), \
                patch.object(probe, "trace_dsp", side_effect=RuntimeError("read failed")), \
                self.assertRaisesRegex(RuntimeError, "read failed"):
            probe.playback(player, Immediate(), 20, compare=True, trace=[], stop=probe.Event())
        self.assertEqual(player.stdin.getvalue(), probe.SILENCE * 30)

    def test_limit_and_channels(self):
        blocks = probe.tone()
        self.assertEqual(len(blocks), 10)
        self.assertTrue(all(len(b) == len(probe.SILENCE) for b in blocks))
        pcm = struct.unpack("<96000h", b"".join(blocks))
        for side, period in enumerate((32, 48)):
            channel = pcm[side::2]
            self.assertEqual(max(map(abs, channel)), 4096)
            self.assertEqual(channel[0], 0)
            self.assertEqual(channel[-1], 0)
            self.assertEqual(channel[480:960], channel[480+period:960+period])

    @patch.object(status, "alsa_api")
    def test_words(self, get_lib):
        lib = get_lib.return_value
        lib.snd_ctl_open.return_value = 0
        lib.snd_ctl_elem_info_sizeof.return_value = 272
        lib.snd_ctl_elem_value_sizeof.return_value = 1224
        lib.snd_ctl_elem_info.return_value = 0
        lib.snd_ctl_elem_info_get_type.return_value = 4
        lib.snd_ctl_elem_info_get_count.return_value = 4
        lib.snd_ctl_elem_info_is_readable.return_value = 1
        lib.snd_ctl_elem_info_is_volatile.return_value = 1
        lib.snd_ctl_elem_read.return_value = 0
        lib.snd_ctl_elem_value_get_byte.side_effect = lambda value, i: (0, 5, 0, 22)[i]
        with status.dsp_words() as read:
            self.assertEqual(read("field"), 327702)
            self.assertEqual(read("second"), 327702)
        lib.snd_ctl_open.assert_called_once()
        self.assertEqual(lib.snd_ctl_open.call_args.args[1:], (b"hw:XperiaPDX215", 4))
        lib.snd_ctl_close.assert_called_once()
        for name, value in (("info", -1), ("info_get_type", 3), ("info_get_count", 3),
                            ("info_is_readable", 0), ("info_is_volatile", 0), ("read", -1)):
            with self.subTest(name=name), patch.object(lib, "snd_ctl_elem_" + name, return_value=value):
                lib.snd_ctl_close.reset_mock()
                with self.assertRaises(RuntimeError), status.dsp_words() as read:
                    read("field")
                lib.snd_ctl_close.assert_called_once()
        lib.snd_ctl_elem_value_get_byte.side_effect = lambda data, i: 255
        with self.assertRaisesRegex(RuntimeError, "Invalid word"), status.dsp_words() as read:
            read("field")
        lib.snd_ctl_open.return_value = -1
        lib.snd_ctl_close.reset_mock()
        with self.assertRaises(RuntimeError), status.dsp_words():
            self.fail("Opened after failure")
        lib.snd_ctl_close.assert_not_called()

    @patch.object(probe, "dsp_words")
    @patch.object(probe, "check_route")
    def test_guards(self, route, words):
        def normal(key):
            if key.endswith("CAL_SET_STATUS"):
                return 2
            return int(key.endswith("HALO_HEARTBEAT"))

        reader = words.return_value.__enter__.return_value
        reader.side_effect = normal
        previous = probe.sample(None)
        with self.assertRaisesRegex(RuntimeError, "heartbeat"):
            probe.sample(previous)
        for side in "LR":
            for fault in (*probe.FAULTS, "CAL_SET_STATUS"):
                key = side + " DSP1 Protection cd " + fault
                reader.side_effect = lambda k, field=key: 1 if k == field else normal(k)
                with self.subTest(key=key), self.assertRaises(RuntimeError):
                    probe.sample(None)

    def test_no_sound_before_validation(self):
        player = Player()
        with patch.object(probe, "sample", side_effect=RuntimeError("fault")):
            with self.assertRaisesRegex(RuntimeError, "fault"):
                probe.playback(player, Immediate(), 12)
        self.assertEqual(player.stdin.getvalue(), probe.SILENCE * 10)

    def test_loss_of_telemetry(self):
        player = Player()
        with patch.object(probe, "sample", side_effect=[{"L": (1,), "R": (2,)},
                                                        RuntimeError("lost")]):
            with self.assertRaisesRegex(RuntimeError, "lost"):
                probe.playback(player, Immediate(), 12)
        self.assertEqual(player.stdin.getvalue(), probe.SILENCE * 30)

    @patch.object(probe, "READY")
    @patch.object(probe, "control")
    @patch.object(probe.Path, "read_text")
    def test_route(self, interrupts, control, ready):
        ready.stat.return_value.st_size = 0
        route = {"Headphone Jack": "off", "RX_CODEC_DMA_RX_0 Audio Mixer MultiMedia1": "off",
                 "SEN_MI2S_RX Audio Mixer MultiMedia1": "on"}
        for side in "LR":
            route[side + " Protected Speaker Switch"] = "on"
            route[side + " PCM Source"] = "1"
            route[side + " Analog PCM Volume"] = "0"
            route[side + " Digital PCM Volume"] = "449"
        control.side_effect = route.__getitem__
        interrupts.return_value = " 173: 0 0 0 0 msmgpio 36 Level cs35l41, cs35l41"
        probe.check_route(True)
        for key in route:
            with self.subTest(key=key), patch.dict(route, {key: "unexpected"}):
                with self.assertRaises(RuntimeError):
                    probe.check_route(True)
        for line in ("", " 173: 0 0 1 0 msmgpio 36 Level cs35l41, cs35l41"):
            interrupts.return_value = line
            with self.assertRaises(RuntimeError):
                probe.check_route(True)

    def test_stream(self):
        player = Player()
        with patch.object(probe, "sample", return_value={"L": (1,), "R": (2,)}):
            samples = probe.playback(player, Immediate(), 12)
        self.assertEqual(len(samples), 7)
        self.assertEqual(player.stdin.getvalue(),
                         probe.SILENCE * 30 + b"".join(probe.tone()) * 12 + probe.SILENCE * 5)

    def test_compare_stream(self):
        player = Player()
        data = [{s: (i, i, 3, i * 5, 0) for s in "LR"} for i in range(11)]
        data[4]["R"] = (4, 4, 3, 10, 0)
        with patch.object(probe, "sample", side_effect=data):
            samples = probe.playback(player, Immediate(), 20, compare=True)
        self.assertEqual(samples, data)
        pcm = player.stdin.getvalue()
        size = len(probe.SILENCE)
        self.assertEqual(len(pcm), 235 * size)
        self.assertEqual(pcm[:70 * size], probe.SILENCE * 70)
        self.assertEqual(pcm[-45 * size:], probe.SILENCE * 45)
        stereo = b"".join(probe.tone()) * 4
        self.assertEqual(pcm[150 * size:190 * size], stereo)
        for side, start in enumerate((70, 110)):
            mono = pcm[start * size:(start + 40) * size]
            for byte in range(4):
                expected = stereo[byte::4] if byte // 2 == side else bytes(len(stereo) // 4)
                self.assertEqual(mono[byte::4], expected)
        with redirect_stdout(StringIO()) as result:
            probe.report_comparison(samples)
        self.assertIn("left L 4 3 20 0", result.getvalue())
        self.assertIn("quiet R 10 3 50 0", result.getvalue())
        self.assertIn("L SPK_OUTPUT_POWER constant", result.getvalue())
        self.assertIn("peaks responded", result.getvalue())
        with self.assertRaises(RuntimeError):
            probe.report_comparison(samples[:-1])
        for idx, side, exc in ((4, "L", 10), (4, "R", 11), (6, "R", 10)):
            with self.subTest(idx=idx, side=side), redirect_stdout(StringIO()):
                invalid = [pair.copy() for pair in samples]
                invalid[idx][side] = (idx, idx, 3, exc, 0)
                with self.assertRaises(RuntimeError):
                    probe.report_comparison(invalid)

    def test_compare_requires_initial_guard(self):
        player = Player()
        with patch.object(probe, "sample", side_effect=RuntimeError("fault")):
            with self.assertRaisesRegex(RuntimeError, "fault"):
                probe.playback(player, Immediate(), 20, compare=True)
        self.assertEqual(player.stdin.getvalue(), probe.SILENCE * 10)

    def test_levels(self):
        readings = []
        samples = [{s: (1, 0, 0, i, 0) for s in "LR"} for i in range(13)]
        player = Player()
        with patch.object(probe, "sample", side_effect=samples), patch.object(
                probe, "capture_levels", return_value={}) as capture:
            probe.playback(player, Immediate(), 24, readings=readings)
        self.assertEqual(capture.call_count, 6)
        pcm = player.stdin.getvalue()
        levels = []
        for i in range(6):
            start = (30 + i * 40) * len(probe.SILENCE)
            levels.append(probe.marker_levels(pcm[start:start + 192000]))
        for side, index in (("L", 1), ("R", 3)):
            self.assertAlmostEqual(levels[index][side][0], 2048, delta=1)
            self.assertAlmostEqual(levels[index + 1][side][0], 4096, delta=1)
            self.assertEqual(levels[index]["R" if side == "L" else "L"][0], 0)
        with redirect_stdout(StringIO()) as result:
            probe.report_levels(levels, samples)
        self.assertEqual(result.getvalue().count("+6.02 dB"), 2)
        levels[0] = levels[2]
        with self.assertRaisesRegex(RuntimeError, "noise"):
            probe.report_levels(levels, samples)
        for raw in (bytes(20), b"\xff\x7f" * 96000):
            with self.assertRaises(RuntimeError):
                probe.marker_levels(raw)

    @patch.object(probe, "capture_levels", side_effect=AssertionError("unexpected capture"))
    @patch.object(probe, "sample", return_value={"L": (1,), "R": (2,)})
    def test_microphone_opt_in(self, sample, capture):
        for seconds in (12, 20):
            probe.playback(Player(), Immediate(), seconds, compare=seconds == 20)
        capture.assert_not_called()

    @patch.object(probe, "check_mics")
    @patch.object(probe.subprocess, "check_output")
    def test_codec_startup_clip(self, read, mics):
        startup = b"\xff\x7f" * 19200
        read.return_value = startup + bytes(192000)
        self.assertEqual(probe.capture_levels()["L"], (0, 0))
        read.return_value = startup + b"\xff\x7f" + bytes(191998)
        with self.assertRaisesRegex(RuntimeError, "Clipped"):
            probe.capture_levels()


@patch.object(status, "READY")
@patch.object(status, "runtime_states")
@patch.object(status, "dsp_words")
class TestSpeakerStatus(unittest.TestCase):
    def test_no_idle_access(self, word, states, ready):
        ready.is_file.return_value = False
        self.assertEqual(status.snapshot(), {"state": "unprovisioned"})
        states.assert_not_called()
        ready.is_file.return_value = True
        ready.stat.return_value.st_size = 0
        states.return_value = ["suspended", "suspended"]
        self.assertEqual(status.snapshot(), {"state": "suspended"})
        states.return_value = ["active", "suspended"]
        with self.assertRaises(RuntimeError):
            status.snapshot()
        word.assert_not_called()

    def test_active(self, word, states, ready):
        ready.stat.return_value.st_size = 0
        states.return_value = ["active", "active"]
        values = {s + " DSP1 Protection cd CAL_SET_STATUS": 2 for s in "LR"}
        values["R DSP1 Protection cd BDLOG_MAX_EXC"] = 1234
        values["L DSP1 Protection cd BDLOG_VMON_LOW_FLAG"] = 1
        word.return_value.__enter__.return_value.side_effect = lambda name: values.get(name, 0)
        with self.assertRaisesRegex(RuntimeError, "heartbeat"):
            status.snapshot()
        with patch.object(status, "heartbeat", side_effect=[1, 2, 3, 4] * 4):
            result = status.snapshot()
            self.assertEqual(result["state"], "running")
            self.assertEqual(result["channels"]["L"]["raw"]["BDLOG_VMON_LOW_FLAG"], 1)
            self.assertEqual(result["channels"]["R"]["raw"]["BDLOG_MAX_EXC"], 1234)
            values["L DSP1 Protection cd BDLOG_OVER_TEMP_COUNT"] = 1
            self.assertEqual(status.snapshot()["state"], "fault")
            values["L DSP1 Protection cd BDLOG_OVER_TEMP_COUNT"] = 0
            values["R DSP1 Protection cd CAL_SET_STATUS"] = 0
            self.assertEqual(status.snapshot()["state"], "fault")
            states.side_effect = [["active"] * 2, ["suspended"] * 2]
            with self.assertRaisesRegex(RuntimeError, "state changed"):
                status.snapshot()
