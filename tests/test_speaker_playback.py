# SPDX-License-Identifier: GPL-2.0-only
"""Host checks. Never open a PCM or mixer."""
from concurrent.futures import Future
from contextlib import ExitStack, nullcontext, redirect_stdout
import os
from io import BytesIO, StringIO
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from fedora import speaker_status as status
from fedora.tests import speaker_music as music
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
    def test_pipe_close_preserves_monitor_failure(self):
        reader, writer = os.pipe()
        os.close(reader)
        with self.assertRaisesRegex(RuntimeError, "DSP stop"), ExitStack() as stack:
            pipe = stack.enter_context(os.fdopen(writer, "wb"))
            stack.callback(music.close_audio_pipe, pipe)
            pipe.write(b"buffered")
            raise RuntimeError("DSP stop")
        self.assertTrue(pipe.closed)

    def test_gain_timestamps(self):
        rows = [{s: (i/10 + skew, *([0]*9)) for s, skew in (("L", 0), ("R", .015))}
                for i in range(160)]
        with redirect_stdout(StringIO()) as output:
            music.report_gains(rows)
        self.assertIn("median 100.00 ms", output.getvalue())
        self.assertIn("GAIN 159 R 15.915 ", output.getvalue())
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            music.report_gains(rows[:-1])
        rows[-1]["L"] = (16.1,)
        with self.assertRaisesRegex(RuntimeError, "coverage"):
            music.report_gains(rows)

    @patch.object(music.time, "monotonic", side_effect=[0, .04, .11, .11])
    def test_gain_trace_deadline(self, clock):
        proc = Mock()
        proc.poll.return_value = None
        stop = Mock()
        stop.is_set.return_value = False
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            music.monitor_gains(stop, lambda side: [0]*26, proc)
        proc.terminate.assert_called_once_with()
        stop.wait.assert_not_called()

    def test_gain_trace_stops_on_read_failure(self):
        with self.assertRaisesRegex(RuntimeError, "short test"):
            music.play("test", 3600, gain_trace=True)
        proc = Mock(stdin=BytesIO())
        proc.poll.return_value = None
        trace = Mock(side_effect=RuntimeError("L thermal read failed"))
        with (patch.object(music, "score", return_value=bytes(192000)),
              patch.object(music.pwd, "getpwnam", return_value=Mock(pw_uid=1000)),
              patch.object(music.sp, "check_output", return_value=f'node.name = "{music.SINK}"'),
              patch.object(music.sp, "Popen", return_value=nullcontext(proc)),
              patch.object(probe, "check_idle"), patch.object(probe, "expect"),
              patch.object(probe, "locked_element", return_value=nullcontext((lambda: 20, None))),
              patch.object(probe, "thermal_reader", return_value=nullcontext(trace)),
              patch.object(probe, "dsp_words", return_value=nullcontext()),
              patch.object(probe, "read_pair"), patch.object(music, "guard"),
              redirect_stdout(StringIO()) as output,
              self.assertRaisesRegex(RuntimeError, "thermal read failed")):
            music.play("test", 16, gain_trace=True)
        proc.terminate.assert_called_once_with()
        self.assertNotIn("PASS", output.getvalue())

    @patch.object(probe, "expect")
    def test_amplifier_bus_discovery(self, expect):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            driver = root / "sys/bus/i2c/drivers/cs35l41"
            maps = root / "sys/kernel/debug/regmap"
            for side, chip in (("L", "5-0040"), ("R", "5-0041")):
                node = driver / chip / "of_node"
                node.mkdir(parents=True)
                (node / "sound-name-prefix").write_bytes(side.encode() + b"\0")
                (node / "cirrus,subsystem-id").write_bytes(b"sony-pdx215\0")
                (maps / chip).mkdir(parents=True)
                for name in ("range", "registers"):
                    (maps / chip / name).touch()
            with patch.object(probe, "Path", lambda path: root / path.lstrip("/")):
                (driver / "4-0040").mkdir()
                self.assertEqual(probe.amplifier_maps(),
                                 {"L": maps / "5-0040", "R": maps / "5-0041"})
                (driver / "4-0041").mkdir()
                with self.assertRaisesRegex(RuntimeError, "ambiguous"):
                    probe.amplifier_maps()

    @patch.object(probe, "expect")
    @patch.object(probe, "check_route")
    def test_prime_one_buffer(self, route, expect):
        for fault in (None, "writei", "start", "nonblock", "drain", "state"):
            with self.subTest(fault=fault):
                lib = Mock()
                def params(handle, size, period):
                    size._obj.value = 3840
                    period._obj.value = 960
                    return 0
                lib.snd_pcm_get_params.side_effect = params
                lib.snd_pcm_state.side_effect = [2, 2 if fault == "start" else 3,
                                                 3 if fault == "state" else 1]
                lib.snd_pcm_writei.return_value = 3839 if fault == "writei" else 3840
                for name in ("nonblock", "drain"):
                    getattr(lib, "snd_pcm_" + name).return_value = -1 if fault == name else 0
                if fault:
                    with self.assertRaises(RuntimeError):
                        probe.prime_silence(lib, None)
                    lib.snd_pcm_drop.assert_called_once_with(None)
                else:
                    with redirect_stdout(StringIO()):
                        probe.prime_silence(lib, None)
                    lib.snd_pcm_drop.assert_not_called()
                    lib.snd_pcm_drain.assert_called_once_with(None)
                    route.assert_called_once_with(False)
                lib.snd_pcm_writei.assert_called_once_with(None, bytes(15360), 3840)

    @patch.object(probe, "expect")
    def test_prime_rejects_rounded_period_before_write(self, expect):
        lib = Mock()

        def params(handle, size, period):
            size._obj.value = 4320
            period._obj.value = 1440
            return 0

        lib.snd_pcm_get_params.side_effect = params
        with self.assertRaisesRegex(RuntimeError, "4320/1440"):
            probe.prime_silence(lib, None)
        lib.snd_pcm_writei.assert_not_called()

    @staticmethod
    def gain_response(name, index):
        scale = ("-86.00dB,step=2.00dB,mute=1" if name == probe.VOLUME else
                 "0.50dB,step=1.00dB,mute=0")
        return (f"numid=108,iface=MIXER,name='{name}'\n"
                "  ; type=INTEGER,access=rw---R--,values=1,min=0,max=20,step=0\n"
                f"  : values={index}\n  | dBscale-min={scale}\n")

    @patch.object(probe, "check_idle")
    @patch.object(probe, "installed_tuning")
    @patch.object(probe, "read_control")
    def test_idle_gain_audit(self, read, tuning, idle):
        for level, target in [(20, "-46.0 dB"), (1, "-84.0 dB"), (0, "mute")]:
            read.side_effect = lambda name: self.gain_response(name, level if name == probe.VOLUME else 0)
            with redirect_stdout(StringIO()) as output:
                probe.audit_gains()
            self.assertIn(f"target {target},", output.getvalue())
            self.assertEqual(output.getvalue().count("difference -18.0 dB"), 2)
        self.assertEqual(tuning.call_count, 3)
        self.assertEqual(idle.call_count, 6)
        read.side_effect = lambda name: self.gain_response(name, int(name == "R Analog PCM Volume"))
        with self.assertRaisesRegex(RuntimeError, "R analog"):
            probe.audit_gains()

    @patch.object(probe, "read_control")
    def test_unity_gain_encoding(self, read):
        for level in (20, 21, 43, 44):
            read.return_value = self.gain_response(probe.VOLUME, level).replace("max=20", "max=43")
            if level == 44:
                with self.assertRaises(RuntimeError):
                    probe.gain_setting(probe.VOLUME, -86, 2, True)
            else:
                self.assertEqual(probe.gain_setting(probe.VOLUME, -86, 2, True),
                                 (level, 43, -86 + 2 * level))
        name = "L Analog PCM Volume"
        read.return_value = self.gain_response(name, 0).replace("max=20", "max=43")
        with self.assertRaises(RuntimeError):
            probe.gain_setting(name, .5, 1, False)

    @patch.object(probe, "read_control")
    def test_reject_changed_gain_encoding(self, read):
        response = self.gain_response(probe.VOLUME, 20)
        for old, new in (("max=20", "max=44"), ("-86.00", "-84.00"), ("2.00dB", "1.00dB"),
                         ("mute=1", "mute=0"), ("values=20", "values=21"),
                         ("values=20", "values=20\n  : values=0"), ("Protected", "Unknown")):
            read.return_value = response.replace(old, new)
            with self.subTest(old=old), self.assertRaises(RuntimeError):
                probe.gain_setting(probe.VOLUME, -86, 2, True)

    def test_preload_memory_bounds(self):
        words = tuple(range(1470))
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "range").write_text("0-4\n3400000-3401ff4\n")
            # HALO YM base = 14. Packed offset 308 starts at word 116.
            rows = b"".join(f"{0x34001d0 + 4*i:07x}: {w:08x}\n".encode()
                            for i, w in enumerate(words))
            path = directory / "registers"
            prefix = bytes(118 * 18)
            path.write_bytes(prefix + rows)
            probe.verify_ym(directory, words, "L")
            for index in (0, 603, 1467, 1468, 1469):
                bad = list(words)
                bad[index] ^= 1
                with self.assertRaisesRegex(RuntimeError, f"YM word {116 + index}"):
                    probe.verify_ym(directory, bad, "R")
            for data in (rows[:-1], rows[18:] + rows[:18], rows.replace(b"00000000", b"XXXXXXXX")):
                path.write_bytes(prefix + data)
                with self.assertRaises(RuntimeError):
                    probe.verify_ym(directory, words, "L")
            for ranges in ("0-3", "0-8\n8-c", "garbage", "3400000-34018c0\n34018c8-3401ff4"):
                with self.assertRaises(RuntimeError):
                    probe.register_position(ranges, 0x34001d0, 1470)

    @patch.object(probe, "alsa_api")
    def test_preload_is_boolean(self, api):
        lib = api.return_value
        for obj in ("id", "info", "value"):
            getattr(lib, "snd_ctl_elem_" + obj + "_sizeof").return_value = 256
        for op in ("open", "elem_info", "elem_read", "elem_write", "elem_lock"):
            getattr(lib, "snd_ctl_" + op).return_value = 0
        lib.snd_ctl_elem_info_get_type.return_value = 1
        lib.snd_ctl_elem_info_get_count.return_value = 1
        lib.snd_ctl_elem_value_get_boolean.side_effect = [0, 1, 0]
        with probe.locked_element("L DSP1 Preload Switch") as (read, write):
            self.assertEqual(read(), 0)
            write(1)
            write(0)
            with self.assertRaises(RuntimeError):
                write(20)
        lib.snd_ctl_elem_info_get_min.assert_not_called()
        lib.snd_ctl_elem_info_get_max.assert_not_called()
        lib.snd_ctl_elem_value_set_integer.assert_not_called()
        self.assertEqual(lib.snd_ctl_elem_write.call_count, 2)
        lib.snd_ctl_close.assert_called_once()

    def test_preload_logger(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory/"range").write_text("2800000-280037c\n")
            rows = [f"{0x2800000+4*i:07x}: 00000000\n" for i in range(0xe0)]
            for index in (None, 0x98, 0xd6, 0xdb, 0xdf):
                data = rows.copy()
                if index:
                    data[index] = data[index].replace(": 00000000", ": 00000001")
                (directory/"registers").write_text("".join(data))
                with self.assertRaisesRegex(RuntimeError, "preload") if index else nullcontext():
                    probe.verify_idle_logger(directory, "L")

    @patch.object(probe, "check_idle")
    @patch.object(probe, "installed_tuning", return_value={"L": (), "R": ()})
    @patch.object(probe, "expect")
    @patch.object(probe.Path, "glob", return_value=[Path("4-0040")])
    @patch.object(probe.Path, "is_dir", return_value=True)
    @patch.object(probe.Path, "is_file", return_value=True)
    @patch.object(probe, "check_shutdown")
    @patch.object(probe, "verify_idle_logger")
    @patch.object(probe, "verify_ym")
    @patch.object(probe, "locked_element")
    def test_preload_cleanup(self, lock, verify, logger, shutdown, *unused):
        for busy, failure in ((True, None), (False, None), (False, OSError()), (False, SystemExit())):
            left, right = Mock(), Mock()
            lock.side_effect = [nullcontext((lambda: 0, left)), nullcontext((lambda: busy, right))]
            verify.side_effect = [failure, None]
            shutdown.reset_mock()
            failure_type = RuntimeError if busy else type(failure)
            outcome = self.assertRaises(failure_type) if busy or failure is not None else nullcontext()
            nodes = [b"L\0", b"sony-pdx215\0", b"R\0", b"sony-pdx215\0"]
            with patch.object(probe.Path, "read_bytes", side_effect=nodes), redirect_stdout(StringIO()), outcome:
                probe.verify_preloaded()
            self.assertEqual(left.call_args_list, [] if busy else [call(1), call(0)])
            self.assertEqual(right.call_args_list, [] if busy or failure else [call(1), call(0)])
            self.assertEqual(shutdown.call_count, int(not busy))

    @patch.object(probe, "check_route")
    @patch.object(probe, "read_pair")
    @patch.object(probe.time, "sleep")
    @patch.object(probe.time, "monotonic")
    @patch.object(probe.ct, "CDLL")
    def test_running_phase(self, load, clock, sleep, pair, route):
        pcm = load.return_value
        pcm.snd_pcm_state.return_value = 3
        refill = pcm.refill
        previous = {"L": (7,), "R": (6,)}
        clock.side_effect = [i / 10 + offset for i in range(6)
                             for offset in ((0, .01, .02) if i else (.01, .02))]
        trace = probe.sample_phase(pcm, None, None, 0, previous, refill, duration_ms=500)
        self.assertEqual(len(trace), 6)
        self.assertEqual(refill.call_count, 5)
        self.assertEqual(pair.call_args_list[0].args[1], previous)
        route.assert_called_once_with(True, ramp=True)
        clock.side_effect = [.15]
        with self.assertRaisesRegex(RuntimeError, "Late"):
            probe.sample_phase(pcm, None, None, 0, previous, refill)
        pcm.snd_pcm_state.return_value = 4
        with self.assertRaisesRegex(RuntimeError, "left RUNNING"):
            probe.sample_phase(pcm, None, None, 0, previous, refill)

    @patch.object(probe.ct, "CDLL")
    def test_silence_only(self, load):
        pcm = load.return_value
        def params(handle, size, period):
            size._obj.value = 24000
            period._obj.value = 6000
            return 0
        pcm.snd_pcm_get_params.side_effect = params
        pcm.snd_pcm_writei.side_effect = lambda handle, data, frames: frames
        pcm.snd_pcm_avail_update.side_effect = [0, 6000, -32, 24001, 6000]
        refill = probe.silence_writer(pcm, None)
        refill()
        refill()
        self.assertEqual([c.args[2] for c in pcm.snd_pcm_writei.call_args_list], [24000, 6000])
        for call in pcm.snd_pcm_writei.call_args_list:
            self.assertEqual(call.args[1], bytes(96000))
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "availability"):
                refill()
        pcm.snd_pcm_writei.side_effect = None
        pcm.snd_pcm_writei.return_value = 5999
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            refill()

    @patch.object(probe, "check_idle")
    @patch.object(probe, "dsp_words")
    @patch.object(probe, "silence_writer")
    @patch.object(probe, "sample_phase")
    @patch.object(probe.ct, "CDLL")
    def test_silence_requires_prepare_and_drops_on_error(self, load, phase, writer, words, idle):
        pcm = load.return_value
        pcm.snd_pcm_open.return_value = pcm.snd_pcm_set_params.return_value = 0
        pcm.snd_pcm_state.return_value = 2
        phase.side_effect = [RuntimeError("prepare guard"), RuntimeError("long guard"), [(2, {"L": (7,), "R": (6,)})],
                             RuntimeError("running guard")]
        with self.assertRaisesRegex(RuntimeError, "prepare guard"):
            probe.probe_startup(silence_ms=500)
        self.assertEqual(phase.call_args.kwargs["duration_ms"], 500)
        with self.assertRaisesRegex(RuntimeError, "long guard"):
            probe.probe_startup(silence_ms=20000)
        self.assertEqual(phase.call_args.kwargs["duration_ms"], 20000)
        writer.assert_not_called()
        pcm.snd_pcm_drop.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "running guard"):
            probe.probe_startup(silence_ms=2000)
        self.assertEqual(phase.call_args.args[4], {"L": (7,), "R": (6,)})
        pcm.snd_pcm_drop.assert_called_once()
        self.assertEqual(pcm.snd_pcm_close.call_count, 3)

    @patch.object(probe, "check_idle")
    @patch.object(probe, "check_shutdown")
    @patch.object(probe, "check_route")
    @patch.object(probe, "report_phase")
    @patch.object(probe, "dsp_words")
    @patch.object(probe, "silence_writer")
    @patch.object(probe, "sample_phase")
    @patch.object(probe.ct, "CDLL")
    def test_reprepare(self, load, phase, writer, words, report, route, shutdown, idle):
        pcm = load.return_value
        pcm.snd_pcm_open.return_value = pcm.snd_pcm_set_params.return_value = 0
        pcm.snd_pcm_prepare.return_value = pcm.snd_pcm_drop.return_value = 0
        pcm.snd_pcm_close.return_value = 0
        pcm.snd_pcm_state.side_effect = [2, 1] * 3
        pairs = [{"L": (i,), "R": (i,)} for i in range(6)]
        phase.side_effect = [[(2, pair)] for pair in pairs]
        with redirect_stdout(StringIO()) as out:
            probe.probe_startup(silence_ms=2000, reprepare=True)
        self.assertIn("Cycle 3", out.getvalue())
        self.assertEqual([c.args[4] for c in phase.call_args_list], [None] + pairs[:-1])
        self.assertEqual([c.args for c in route.call_args_list], [(False,)] * 3)
        pcm.snd_pcm_open.assert_called_once()
        pcm.snd_pcm_set_params.assert_called_once()
        self.assertEqual(pcm.snd_pcm_prepare.call_count, 2)
        self.assertEqual(pcm.snd_pcm_drop.call_count, 3)
        pcm.snd_pcm_close.assert_called_once()
        shutdown.assert_called_once()
        for state, result, error in ((3, 0, "drop"), (1, -5, "reprepare")):
            pcm.snd_pcm_state.side_effect = [2, state]
            pcm.snd_pcm_prepare.return_value = result
            phase.side_effect = [[(2, pair)] for pair in pairs[:2]]
            with self.assertRaisesRegex(RuntimeError, error):
                probe.probe_startup(silence_ms=2000, reprepare=True)
        self.assertEqual(pcm.snd_pcm_close.call_count, 3)
        self.assertEqual(writer.call_count, 5)

    @patch.object(probe, "runtime_states", return_value=["suspended"] * 2)
    @patch.object(probe.Path, "read_bytes", return_value=b"sony,pdx215-generic\0")
    @patch.object(probe, "check_route")
    @patch.object(probe, "dsp_words")
    @patch.object(probe.ct, "CDLL")
    def test_prepare_without_start(self, load, words, route, board, states):
        pcm = load.return_value
        pcm.snd_pcm_open.return_value = pcm.snd_pcm_set_params.return_value = 0
        pcm.snd_pcm_close.return_value = 0
        pcm.snd_pcm_state.return_value = 2
        beats = iter(i // 2 for i in range(42))
        def read(name):
            if name.endswith("HALO_HEARTBEAT"):
                return next(beats)
            if name.endswith("CAL_SET_STATUS"):
                return 2
            return int(name.endswith(probe.VMON_FLAG))
        words.return_value.__enter__.return_value.side_effect = read
        with patch.object(probe.time, "sleep"), redirect_stdout(StringIO()) as out:
            probe.probe_startup()
        self.assertIn("21 DSP pairs", out.getvalue())
        self.assertIn("R BDLOG_VMON_LOW_FLAG raw 1 1 nonzero 21", out.getvalue())
        self.assertEqual([c.args for c in route.call_args_list], [(False,)] * 3)
        self.assertEqual(pcm.snd_pcm_open.call_args.args[1:], (b"hw:XperiaPDX215,0", 0, 1))
        self.assertEqual(pcm.snd_pcm_set_params.call_args.args[1:], (2, 3, 2, 48000, 0, 500000))
        self.assertEqual({c[0] for c in pcm.method_calls},
                         {"snd_pcm_open", "snd_pcm_set_params", "snd_pcm_state", "snd_pcm_close"})
        pcm.snd_pcm_close.assert_called_once()

    @patch.object(probe, "check_idle")
    @patch.object(probe, "dsp_words")
    @patch.object(probe.ct, "CDLL")
    def test_prepare_aborts_and_closes(self, load, words, idle):
        pcm = load.return_value
        pcm.snd_pcm_open.return_value = -16
        with self.assertRaisesRegex(RuntimeError, "open failed"):
            probe.probe_startup()
        pcm.snd_pcm_close.assert_not_called()
        pcm.snd_pcm_open.return_value = 0
        pcm.snd_pcm_set_params.return_value = -22
        with self.assertRaisesRegex(RuntimeError, "preparation failed"):
            probe.probe_startup()
        pcm.snd_pcm_set_params.return_value = 0
        pcm.snd_pcm_state.return_value = 3
        with self.assertRaisesRegex(RuntimeError, "left PREPARED"):
            probe.probe_startup()
        pcm.snd_pcm_state.return_value = 2
        words.return_value.__enter__.return_value.side_effect = RuntimeError("unreadable")
        with self.assertRaisesRegex(RuntimeError, "unreadable"):
            probe.probe_startup()
        self.assertEqual(pcm.snd_pcm_close.call_count, 3)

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

    def test_vmon_edges_per_trace(self):
        def row(low):
            return (1, *(low if name == probe.VMON_FLAG else 0 for name in probe.TRACE_FIELDS))
        trace = [(10 + index/10, {"L": row(low), "R": row(1)})
                 for index, low in enumerate((1, 1, 0, 1, 0))]
        with redirect_stdout(StringIO()) as result:
            probe.report_trace(trace)
        text = result.getvalue()
        self.assertIn("L VMON low 1->0 observed 2, first adjacent sample times 100.0/200.0 ms", text)
        self.assertIn("L VMON low 0->1 observed 1", text)
        self.assertIn("R VMON low 1->0 observed 0", text)
        with redirect_stdout(StringIO()) as result:
            probe.report_trace(trace[:2])
            probe.report_trace(trace[2:4])
        self.assertNotIn("1->0 observed 1", result.getvalue())
        trace[-1][1]["R"] = row(2)
        with redirect_stdout(StringIO()), self.assertRaisesRegex(RuntimeError, "R BDLOG_VMON_LOW_FLAG"):
            probe.report_trace(trace)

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

    def test_trace_single_count_changes(self):
        windows = [(i * 4, i * 4 + 2) for i in range(len(probe.PHASES))]
        trace = []
        for i, (start, end) in enumerate(windows):
            for n in range(6):
                left = {"CSPL_TEMPERATURE": 327704 + (n % 2),
                        "SPK_OUTPUT_POWER": int(i == 1 and n == 4)}
                right = {"CSPL_TEMPERATURE": 327680 - (i == 2 and n == 2),
                         "BDLOG_MAX_TEMP": 327680 + (i >= 3)}
                pair = {side: (1, *(data.get(f, 0) for f in probe.TRACE_FIELDS))
                        for side, data in (("L", left), ("R", right))}
                trace.append((start + .2 * (n + 1), pair))
        with redirect_stdout(StringIO()) as result:
            probe.report_trace(trace, windows)
        lines = result.getvalue().splitlines()
        for line in ("1 left L SPK_OUTPUT_POWER 0 1 outside 1/6",
                     "1 left R SPK_OUTPUT_POWER 0 0 outside 0/6",
                     "2 right R CSPL_TEMPERATURE 327679 327680 outside 1/6",
                     "3 stereo L CSPL_TEMPERATURE 327704 327705 outside 0/6",
                     "4 quiet R BDLOG_MAX_TEMP 327681 327681 outside 6/6"):
            self.assertIn(line, lines)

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

    def test_logger_sweep_windows(self):
        phases = probe.INPUT_PEAKS
        windows = [(4*i + 2, 4*i + 4) for i in range(len(phases))]
        trace = [(start + n/10, {s: (1,) + (0,)*len(probe.TRACE_FIELDS) + (i, 42)
                                  for s in "LR"})
                 for i, (start, _) in enumerate(windows) for n in range(2, 20)]
        with redirect_stdout(StringIO()) as out:
            probe.report_trace(trace, windows, phases)
        self.assertEqual(out.getvalue().splitlines().count("4096 L 0/18"), 2)
        self.assertIn("30720 R 0/18", out.getvalue())
        with redirect_stdout(StringIO()), self.assertRaisesRegex(RuntimeError, "coverage"):
            probe.report_trace(trace[:-15], windows, phases)
        with self.assertRaisesRegex(RuntimeError, "level-20"):
            probe.run(32, headroom=17, trace_mode=True, logger_mode=True)

    def test_checked_gains(self):
        positions = dict(zip((*probe.GAIN_SLOTS, "attenuation"), range(7)))
        unity = 0x7fffff
        words = (unity, unity, unity, 0, unity, 524288, unity)
        read = Mock(side_effect=words)
        self.assertEqual(probe.checked_gains(read, positions), words)
        self.assertEqual(read.call_args_list,
                         [call(i, 0x02801618 + 4*i) for i in range(6)] +
                         [call(6, 0x02800378)])
        for i in (0, 1, 2, 4, 5, 6):
            with self.subTest(i=i), self.assertRaises(RuntimeError):
                probe.checked_gains(Mock(side_effect=words[:i]+(0,)+words[i+1:]), positions)
        for path, attenuation, message in (
                (unity//2, unity//2, "Reduced DSP gain"),
                (unity, unity//2, "disagree"),
                (unity//2, unity, "disagree"),
                (unity, unity+1, "Invalid gain")):
            data = (unity, path, path, 0, unity, 524288, attenuation)
            with self.subTest(data=data), self.assertRaisesRegex(RuntimeError, message):
                probe.checked_gains(Mock(side_effect=data), positions)
        with self.assertRaises(OSError):
            probe.checked_gains(Mock(side_effect=OSError("read failed")), positions)

    def test_thermal_slots(self):
        slots = (3, 38, 13, 14, 15, 18, 43, 46, 44, 47, 22, 23, 47, 44, 46, 43, 41, 42, 13)
        positions = {i: 18*i for i in slots}
        positions["selected"] = 999
        data = [1535415, 0xfb0000, 123, 456, 0xfffffd, 12, 3, 6, 0, 0,
                327686, 327680, 0, 0, 8, 4, 10, 8996, 9000, 127]
        reader = Mock(side_effect=data)
        self.assertEqual(probe.thermal_slots(reader, positions),
                         (327686, 327680, 1535415, -327680, 123, 456, -3, 12,
                          3, 6, 0, 0, 0, 0, 8, 4, 10, -4, 127))
        self.assertEqual(reader.call_args_list,
                         [call(18*i, 0x02801550 + 4*i) for i in slots[:-1]] +
                         [call(999, 0x02800278), call(18*13, 0x02801550 + 4*13)])
        for index, value in ((0, 0), (1, 327680), (2, 1 << 24), (15, -1), (17, 0), (18, 65536)):
            bad = data.copy()
            bad[index] = value
            with self.assertRaises(RuntimeError):
                probe.thermal_slots(Mock(side_effect=bad), positions)
        with self.assertRaises(RuntimeError):
            probe.probe_startup(mapped=True)

    def test_mapped_temperature_matches(self):
        row = ["L", 1, 327686, 327688, 327690, 327680, 327678, 327680, 1, 0,
               123, 1535415, -327680, 123, 456, -3, 12, 3, 6, 0, 0, -2, -1, 8, 4]
        self.assertEqual(probe.mapped_temperature_matches(row), (True, True, True))
        for index, value, lost in ((2, 327690, 0), (23, 6, 1), (24, 3, 1),
                                   (21, 0, 2), (22, 0, 2)):
            changed = row.copy()
            changed[index] = value
            expected = [True]*3
            expected[lost] = False
            self.assertEqual(probe.mapped_temperature_matches(changed), tuple(expected))

    def test_thermal_drive(self):
        self.assertAlmostEqual(probe.thermal_drive_estimate(2200), 10.1778, places=4)
        self.assertAlmostEqual(probe.thermal_drive_estimate(550), 0.6361, places=4)
        rows = [[side] + [0]*12 + [v, 180] + [0]*10 + [value, -4, v]
                for side, v, value in (("L", 2200, 10), ("R", 550, 0))]
        with redirect_stdout(StringIO()) as out:
            probe.report_thermal_drive(rows)
        self.assertIn("L S41 median 10, nonzero 1/1", out.getvalue())
        self.assertIn("R S41 median 0, nonzero 0/1", out.getvalue())
        self.assertIn("S42 minus selected -4..-4", out.getvalue())

    def test_thermal_pair(self):
        refs = (100, 200, 300, 400, 500, 2129920, 2132)
        rows = b"280026c: 00000017\n"
        rows += b"".join(f"{0x2801560+i*4:07x}: {value:08x}\n".encode()
                         for i, value in enumerate(refs))
        rows += b"28015a8: 00050002\n28015ac: 00050000\n"
        with tempfile.TemporaryFile() as f:
            def check(data, expected=refs):
                f.seek(0)
                f.write(data)
                f.truncate()
                f.flush()
                return probe.thermal_pair(f, 8*18, 18, expected, 0)

            self.assertEqual(check(rows), (327682, 327680))
            for i in range(len(refs)):
                with self.assertRaisesRegex(RuntimeError, "reference"):
                    check(rows, refs[:i] + (refs[i]+1,) + refs[i+1:])
            with self.assertRaisesRegex(RuntimeError, "CAL_AMBIENT"):
                check(rows.replace(b"00000017", b"0000001a"))
            for bad in (rows[:-1], rows.replace(b"00050002", b"01050002"),
                        rows.replace(b"28015ac", b"28015a8"), rows.replace(b"2801564", b"2801568")):
                with self.assertRaises(RuntimeError):
                    check(bad)

    @patch.object(probe, "check_route")
    @patch.object(probe, "read_pair")
    @patch.object(probe.time, "sleep")
    @patch.object(probe.time, "monotonic", return_value=0)
    def test_muted_thermal_trace(self, clock, sleep, pair, route):
        lib = Mock()
        lib.snd_pcm_state.return_value = 2
        pair.return_value = {s: (1, 200, 300, 1, 0) for s in "LR"}
        read = Mock(return_value=(201, 301))
        rows = probe.thermal_trace(lib, None, lambda key: 202 if "CSPL_" in key else 302, read)
        self.assertEqual(len(rows), 22)
        self.assertEqual(rows[-1], ("R", 10, 200, 201, 202, 300, 301, 302, 1, 0, 1))
        route.assert_called_once_with(False)
        self.assertEqual(len(probe.thermal_trace(lib, None, lambda key: 0, read, 20)), 202)
        for low, power in ((2, 0), (1, 1)):
            pair.return_value["L"] = (1, 200, 300, low, power)
            with self.assertRaisesRegex(RuntimeError, "muted telemetry"):
                probe.thermal_trace(lib, None, None, read)
        lib.snd_pcm_state.return_value = 3
        with self.assertRaisesRegex(RuntimeError, "PREPARED"):
            probe.thermal_trace(lib, None, None, read)
        with self.assertRaisesRegex(RuntimeError, "mute"):
            probe.probe_startup(thermal=True, silence_ms=500)

    def test_logger_word_checks(self):
        rows = b"2800128: 000000fa\n280012c: 000000ab\n"
        with tempfile.TemporaryFile() as f:
            f.write(b"prefix" + rows + b"2800378: 007fffff\n2800118: 000000c1\n")
            f.flush()
            self.assertEqual(probe.read_logger_words(f, 6, 171, 42, 60), (193, 0x7fffff, 250, 171))
            with self.assertRaisesRegex(RuntimeError, "reference"):
                probe.read_logger_words(f, 6, 172, 42, 60)
            with self.assertRaisesRegex(RuntimeError, "attenuation"):
                probe.read_logger_words(f, 6, 171, 6, 60)
            with self.assertRaisesRegex(RuntimeError, "candidate"):
                probe.read_logger_words(f, 6, 171, 42, 42)
            for bad in (rows[:-1], rows[18:]+rows[:18], rows.replace(b"000000fa", b"010000fa"),
                        rows.replace(b"000000ab", b"XXXXXXXX")):
                f.seek(0)
                f.write(bad)
                f.truncate()
                f.flush()
                with self.assertRaisesRegex(RuntimeError, "Invalid XM"):
                    probe.read_logger_words(f, 0, 171, 42, 60)

    @patch.object(probe, "dsp_words")
    def test_logger_preserves_pair_and_deadline(self, words):
        word = words.return_value.__enter__.return_value
        word.side_effect = lambda name: 2 if name.endswith("CAL_SET_STATUS") else 0
        trace = []
        stop = probe.Event()
        logger = Mock(side_effect=[(6, 7, 1, 3), (6, 7, 2, 3)])
        with patch.object(stop, "wait", side_effect=lambda delay: stop.set()):
            probe.trace_dsp(stop, trace, logger)
        self.assertEqual([trace[0][1][side][-2:] for side in "LR"], [(1, 3), (2, 3)])
        for error in (OSError("read"), (2, 3)):
            logger.side_effect = [(1, 3), error]
            with patch.object(probe.time, "monotonic", side_effect=[1, 1.2]), self.assertRaises(
                    OSError if isinstance(error, OSError) else RuntimeError):
                probe.trace_dsp(probe.Event(), trace, logger)
            self.assertEqual(len(trace), 1)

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
            lib.snd_ctl_elem_value_get_byte.side_effect = lambda value, i: (0, 5, 0, 23)[i]
            self.assertEqual(read("second"), 327703)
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
            route[side + " Analog PCM Volume"] = "18"
            route[side + " Digital PCM Volume"] = "449"
        route["Protected Speaker Playback Volume"] = "20"
        control.side_effect = route.__getitem__
        interrupts.return_value = " 173: 0 0 0 0 msmgpio 36 Level cs35l41, cs35l41"
        probe.check_route(True)
        for raw in ("353", "401", "448"):
            with patch.dict(route, {"L Digital PCM Volume": raw, "R Digital PCM Volume": raw}):
                probe.check_route(True, ramp=True)
                with self.assertRaises(RuntimeError):
                    probe.check_route(True)
        for key, raw in (("L Digital PCM Volume", "352"), ("L Digital PCM Volume", "450"),
                         ("R Digital PCM Volume", "352"), ("Protected Speaker Playback Volume", "43")):
            with patch.dict(route, {key: raw}), self.assertRaises(RuntimeError):
                probe.check_route(True, ramp=True)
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

    def test_acoustic_channel_isolation(self):
        patterns = probe.acoustic_patterns()
        self.assertEqual(set(patterns), set(probe.ACOUSTIC_PHASES))
        ref = memoryview(b"".join(probe.tone(hold=True))).cast("h")
        for side, hz in probe.ACOUSTIC_PHASES[1:-1]:
            pcm = memoryview(b"".join(patterns[side, hz])).cast("h")
            dst = "LR".index(side)
            self.assertFalse(any(pcm[1-dst::2]))
            self.assertEqual(pcm[dst::2], ref[probe.marker_frequencies(False).index(hz)::2])
        self.assertEqual(b"".join(patterns["quiet"]), probe.SILENCE*40)

    def test_acoustic_bins(self):
        pcm = b"".join(probe.tone(hold=True))[probe.RATE*4:probe.RATE*8]
        bins = probe.acoustic_levels(pcm)
        for mic, hz in enumerate((1500, 1000)):
            self.assertAlmostEqual(bins[mic, hz][0], 4096, delta=1)
            self.assertLess(bins[mic, 2*hz][0], 1)
        for bad in (pcm[:-1], b"\x00\x80"+pcm[2:]):
            with self.assertRaises(RuntimeError):
                probe.acoustic_levels(bad)

    def test_acoustic_floor(self):
        quiet = {(mic, hz): (1, 1) for mic in range(2) for hz in (1000, 1500, 2000, 3000, 4500)}
        rows = [quiet.copy() for _ in probe.ACOUSTIC_PHASES]
        for i, (_, hz) in enumerate(probe.ACOUSTIC_PHASES[1:-1], 1):
            rows[i][0, hz] = (100, 1)
            rows[i][0, 2*hz] = (10, 1)
        with redirect_stdout(StringIO()) as output:
            probe.report_acoustic(rows)
            self.assertEqual(output.getvalue().count("-20.00 unresolved"), 4)
            rows[-1][0, 1000] = (60, 1)
            with self.assertRaisesRegex(RuntimeError, "Missing acoustic"):
                probe.report_acoustic(rows)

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

    def test_hold_continuity_and_input_budget(self):
        player = Player()
        with patch.object(probe, "sample", return_value={}) as sample:
            probe.playback(player, Immediate(), 20, compare=True, hold=True)
        self.assertEqual(sample.call_count, 11)
        self.assertTrue(all(call.args[1] == 20 for call in sample.call_args_list))
        raw = player.stdin.getvalue()
        size = len(probe.SILENCE)
        self.assertEqual(len(raw), 235 * size)
        self.assertEqual(raw[:70 * size], probe.SILENCE * 70)
        self.assertEqual(raw[190 * size:], probe.SILENCE * 45)
        stereo = struct.unpack("<384000h", raw[150 * size:190 * size])
        burst = struct.unpack("<96000h", b"".join(probe.tone()))
        for side, period in enumerate((32, 48)):
            mono = struct.unpack("<384000h", raw[(70 + 40 * side) * size:(110 + 40 * side) * size])
            samples = stereo[side::2]
            self.assertEqual(mono[side::2], samples)
            self.assertFalse(any(mono[1 - side::2]))
            self.assertEqual((samples[0], samples[-1]), (0, 0))
            self.assertEqual(max(map(abs, samples)), 4096)
            # Include every one-second boundary and the second telemetry interval.
            self.assertEqual(samples[2400:-2400-period], samples[2400+period:-2400])
            self.assertLess(sum(v*v for v in samples), 4 * sum(v*v for v in burst[side::2]))
        with self.assertRaises(RuntimeError):
            probe.tone(8192, hold=True)
        with self.assertRaises(RuntimeError):
            probe.playback(Player(), Immediate(), 12, hold=True)

    def test_compare_requires_initial_guard(self):
        player = Player()
        with patch.object(probe, "sample", side_effect=RuntimeError("fault")):
            with self.assertRaisesRegex(RuntimeError, "fault"):
                probe.playback(player, Immediate(), 20, compare=True)
        self.assertEqual(player.stdin.getvalue(), probe.SILENCE * 10)

    def test_crossed_markers(self):
        for peak in (4096, 30720):
            normal = b"".join(probe.tone(peak))
            swapped = b"".join(probe.tone(peak, crossed=True))
            for byte in range(4):
                self.assertEqual(normal[byte::4], swapped[byte ^ 2::4])
            for marker, _ in probe.marker_levels(swapped, True).values():
                self.assertAlmostEqual(marker, peak, delta=1)
            for marker, _ in probe.marker_levels(swapped).values():
                self.assertLess(marker, 1)
        with self.assertRaisesRegex(RuntimeError, "monitored sweep"):
            probe.run(32, headroom=20, crossed=True)

    def test_headroom_index(self):
        for index in (0, 18, 21, True):
            with self.assertRaisesRegex(RuntimeError, "Unexpected speaker level"):
                probe.playback(Player(), Immediate(), 32, readings=[], headroom=index)
        with patch.object(probe, "check_route") as route, patch.object(
                probe, "dsp_words"), patch.object(probe, "read_pair"):
            probe.sample(None, 17)
            route.assert_called_once_with(True, 17, False)

    def test_headroom(self):
        peaks = (0, 4096, 8192, 16384, 24576, 30720, 4096, 0)
        self.assertEqual(probe.INPUT_PEAKS, peaks)
        player, readings = Player(), []
        capture = [{s: (n/1024, .1) for s in "LR"} for n in peaks]
        samples = [{s: (i, 0, 0, i, 0) for s in "LR"} for i in range(17)]
        with patch.object(probe, "sample", side_effect=samples), patch.object(
                probe, "capture_levels", side_effect=capture):
            probe.playback(player, Immediate(), 32, readings=readings, headroom=20)
        for i, n in enumerate(peaks):
            start = (30 + i * 40) * len(probe.SILENCE)
            window = player.stdin.getvalue()[start:start+192000]
            for marker, _ in probe.marker_levels(window).values():
                self.assertAlmostEqual(marker, n, delta=1)
        with redirect_stdout(StringIO()) as result:
            probe.report_headroom(readings, samples)
        self.assertEqual(result.getvalue().count("30720 17.50 17.50 +0.00"), 2)
        self.assertIn("last input step +1.94 dB, microphone +1.94 dB", result.getvalue())
        # A plateau at the highest input is itself a result. No louder step follows.
        plateau = [pair.copy() for pair in readings]
        plateau[5]["L"] = plateau[4]["L"]
        with redirect_stdout(StringIO()) as result:
            probe.report_headroom(plateau, samples)
        self.assertIn("L last input step +1.94 dB, microphone +0.00 dB", result.getvalue())
        plateau[-1]["R"] = (8, .1)
        with self.assertRaisesRegex(RuntimeError, "reference"), redirect_stdout(StringIO()):
            probe.report_headroom(plateau, samples)
        with self.assertRaisesRegex(RuntimeError, "input peak"):
            probe.tone(32767)
        capture[2]["R"] = (3, .1)
        player = Player()
        with patch.object(probe, "sample", side_effect=samples), patch.object(
                probe, "capture_levels", side_effect=capture), self.assertRaisesRegex(
                    RuntimeError, "stopped increasing"):
            probe.playback(player, Immediate(), 32, readings=[], headroom=17)
        self.assertEqual(len(player.stdin.getvalue()), 150 * len(probe.SILENCE))

    @patch.object(probe, "dsp_words")
    @patch.object(probe, "read_pair")
    @patch.object(probe.time, "monotonic")
    def test_volume_guard(self, clock, read, words):
        baseline = {side: (1, 327680, 327680, 4242, 0) for side in "LR"}
        for side in "LR":
            for name in probe.StepGuard.fields:
                pos = 1 + probe.METRICS.index(name)
                changed = list(baseline[side])
                changed[pos] += 1
                clock.side_effect = [0, .01, .1, .11]
                read.side_effect = [baseline, {**baseline, side: tuple(changed)}]
                guard = probe.StepGuard()
                with redirect_stdout(StringIO()):
                    guard.poll(words)
                with self.assertRaisesRegex(RuntimeError, side + " " + name):
                    guard.poll(words)
                self.assertEqual(guard.count, 1)
        read.side_effect = None
        read.return_value = baseline
        clock.side_effect = [0, .01, .10, .12, .5, .51]
        guard = probe.StepGuard()
        with redirect_stdout(StringIO()):
            guard.poll(words)
            guard.poll(words)
        self.assertEqual(guard.count, 2)
        self.assertAlmostEqual(guard.max_gap, .11)
        with self.assertRaisesRegex(RuntimeError, "Stale"):
            guard.poll(words)
        clock.side_effect = [1, 1.11]
        with self.assertRaisesRegex(RuntimeError, "Slow"):
            probe.StepGuard().poll(words)
        for bad in ((1, 0, 327680, 4242, 0), (1, 327680, 327680, 4242, 1),
                    (1, 0xffffff, 327680, 4242, 0), (1, 327680, 0xffffff, 4242, 0)):
            with self.assertRaisesRegex(RuntimeError, "unexpected quiet"):
                probe.StepGuard().check({**baseline, "R": bad})

    @patch.object(probe, "dsp_words")
    def test_guard_interrupts_blocked_player(self, words):
        # The feeder cannot poll for a failure while a pipe write is stuck.
        player = Mock()
        killed, blocked, release = probe.Event(), probe.Event(), probe.Event()
        player.kill.side_effect = killed.set
        pair = {side: (1, 327680, 327680, 0, 0) for side in "LR"}
        def stall(word, previous, fields):
            if previous:
                blocked.set()
                release.wait(3)
            return pair

        guard = probe.StepGuard()
        with patch.object(probe, "read_pair", side_effect=stall), redirect_stdout(StringIO()):
            try:
                guard.start(player)
                self.assertTrue(blocked.wait(1))
                self.assertTrue(killed.wait(1))
                self.assertTrue(guard.reader.is_alive())
                with self.assertRaisesRegex(RuntimeError, "Slow"):
                    guard.require_live()
            finally:
                release.set()
                guard.done.set()
                guard.reader.join(1)
                guard.timer.join(1)
        player.kill.assert_called_once_with()

    def test_initial_read_timeout(self):
        guard, player = probe.StepGuard(), Mock()
        release = probe.Event()
        with patch.object(probe, "dsp_words"), patch.object(
                probe, "read_pair", side_effect=lambda *a: release.wait(2)):
            try:
                with self.assertRaisesRegex(RuntimeError, "Slow"):
                    guard.start(player)
                player.kill.assert_called_once_with()
            finally:
                release.set()
                guard.reader.join(1)
                guard.timer.join(1)

    def test_guard_cancellation_during_mixer_read(self):
        guard, write = probe.StepGuard(), Mock()
        guard.player = Mock()
        guard.ready.set()
        guard.sample_ready.set()
        guard.last = probe.time.monotonic()
        def fail_during_read():
            guard.fail(RuntimeError("DSP stopped"))
            return 17
        with patch.object(probe, "locked_volume", return_value=nullcontext((fail_during_read, write))):
            with self.assertRaisesRegex(RuntimeError, "DSP stopped"):
                guard.change(17, 18)
        write.assert_not_called()
        guard.player.kill.assert_called_once_with()

    def test_volume_steps(self):
        guard = Mock()
        guard.max_gap = .1
        player = Player()
        capture = [{s: (n, 0.1) for s in "LR"} for n in (0, 10, 5.01, 6.31, 7.94, 10, 0)]
        with patch.object(probe, "sample", return_value={}), patch.object(
                probe, "capture_levels", side_effect=capture), patch.object(
                probe, "step_sample", return_value={}) as step, redirect_stdout(StringIO()):
            probe.playback(player, Immediate(), 28, readings=[], guard=guard, stop=probe.Event())
        self.assertEqual([call.args for call in guard.change.call_args_list],
                         [(20, 17), (17, 18), (18, 19), (19, 20)])
        for i in range(7):
            start = (30 + i * 40) * len(probe.SILENCE)
            for value, _ in probe.marker_levels(player.stdin.getvalue()[start:start+192000]).values():
                self.assertAlmostEqual(value, 2048 if 1 <= i <= 5 else 0, delta=1)
        self.assertEqual(guard.check.call_count, 14)
        marker = b"".join(probe.tone(2048, hold=True))
        self.assertEqual(player.stdin.getvalue()[70*len(probe.SILENCE):270*len(probe.SILENCE)],
                         marker * 5)
        for bad in ((10, 0.1), (12.59, 9), (24, 0.1)):
            capture[2]["R"] = bad
            with patch.object(probe, "sample", return_value={}), patch.object(
                    probe, "capture_levels", side_effect=capture), patch.object(
                    probe, "step_sample", return_value={}) as step, redirect_stdout(StringIO()), \
                    self.assertRaises(RuntimeError):
                probe.playback(Player(), Immediate(), 28, readings=[], guard=guard, stop=probe.Event())
            step.assert_called_once_with({}, 17)

    def test_volume_guard_aborts_before_first_raise(self):
        guard = probe.StepGuard()
        guard.start = Mock()
        guard.require_live = Mock()
        guard.previous = {"L": (), "R": ()}
        guard.baseline = {(side, k): 0 if k == "SPK_OUTPUT_POWER" else 327680
                          for side in "LR" for k in guard.fields}
        pair = {side: (1, 327680, 327680, 4242, 0) for side in "LR"}
        hot = {**pair, "R": (2, 327681, 327680, 4304, 0)}
        capture = [{s: (n, 0.1) for s in "LR"} for n in (0, 10)]
        with patch.object(probe, "sample", side_effect=[pair] * 4 + [hot]), patch.object(
                probe, "capture_levels", side_effect=capture), patch.object(
                probe, "step_sample") as step, patch.object(probe, "dsp_words"), patch.object(
                probe, "read_pair", return_value=pair), redirect_stdout(StringIO()), \
                self.assertRaisesRegex(RuntimeError, "R CSPL_TEMPERATURE"):
            probe.playback(Player(), Immediate(), 28, readings=[], guard=guard, stop=probe.Event())
        step.assert_not_called()

    def test_volume_restore(self):
        for current in (0, 20, 18, 19, 43):
            write = Mock()
            with patch.object(probe, "control", return_value="20"), patch.object(
                    probe, "locked_volume", return_value=nullcontext((lambda: current, write))), \
                    self.assertRaisesRegex(RuntimeError, "test failure"):
                with probe.temporary_volume() as guard:
                    guard.owned = {18}
                    raise RuntimeError("test failure")
            if current == 18:
                write.assert_called_once_with(20)
            else:
                write.assert_not_called()
        with patch.object(probe, "control", return_value="17"):
            with self.assertRaises(RuntimeError), probe.temporary_volume():
                self.fail("unexpected start")

    def test_failed_restore_preserves_first_error(self):
        for mute_error in (None, OSError("mute rejected")):
            write = Mock(side_effect=[OSError("blocked"), mute_error])
            with patch.object(probe, "control", return_value="20"), patch.object(
                    probe, "locked_volume", return_value=nullcontext((lambda: 19, write))), \
                    self.assertRaisesRegex(RuntimeError, "DSP fault") as result:
                with probe.temporary_volume() as guard:
                    guard.owned = {19}
                    raise RuntimeError("DSP fault")
            self.assertEqual([x.args[0] for x in write.call_args_list], [20, 0])
            self.assertIn("Unverified" if mute_error else "verified mute",
                          result.exception.__notes__[0])

    @patch.object(probe, "alsa_api")
    def test_locked_volume(self, api):
        lib = api.return_value
        for obj in ("id", "info", "value"):
            getattr(lib, "snd_ctl_elem_" + obj + "_sizeof").return_value = 256
        for op in ("open", "elem_info", "elem_read", "elem_write", "elem_lock"):
            getattr(lib, "snd_ctl_" + op).return_value = 0
        lib.snd_ctl_elem_info_get_type.return_value = 2
        lib.snd_ctl_elem_info_get_count.return_value = 1
        lib.snd_ctl_elem_info_get_min.return_value = 0
        lib.snd_ctl_elem_info_get_max.return_value = 20
        lib.snd_ctl_elem_value_get_integer.side_effect = [20, 17, 0, 0, 17, 17]
        guard = probe.StepGuard()
        guard.last = probe.time.monotonic()
        guard.ready.set()
        guard.sample_ready.set()
        guard.change(20, 17)
        with self.assertRaisesRegex(RuntimeError, "externally"):
            guard.change(17, 18)
        guard.restore()  # manual mute
        self.assertEqual(lib.snd_ctl_elem_write.call_count, 1)
        self.assertEqual(lib.snd_ctl_close.call_count, 3)
        seq = [entry[0] for entry in lib.method_calls]
        self.assertLess(seq.index("snd_ctl_elem_lock"), seq.index("snd_ctl_elem_read"))
        self.assertEqual(seq[seq.index("snd_ctl_elem_write")+1], "snd_ctl_elem_read")
        self.assertIs(lib.snd_ctl_elem_write.call_args.args[0], lib.snd_ctl_elem_lock.call_args_list[0].args[0])
        with self.assertRaisesRegex(RuntimeError, "verify"):
            guard.change(17, 18)
        lib.snd_ctl_elem_lock.return_value = -16
        with self.assertRaisesRegex(RuntimeError, "busy"):
            guard.change(17, 18)
        self.assertEqual(lib.snd_ctl_close.call_count, 5)
        guard.player = Mock()
        lib.snd_ctl_elem_lock.return_value = 0
        lib.snd_ctl_elem_value_get_integer.side_effect = [17]
        lib.snd_ctl_elem_value_set_integer.side_effect = lambda *a: guard.fail(RuntimeError("trip"))
        with self.assertRaisesRegex(RuntimeError, "trip"):
            guard.change(17, 18)
        self.assertEqual(lib.snd_ctl_elem_write.call_count, 2)
        for target in (0, 19, 23, 24, 43):
            with self.assertRaisesRegex(RuntimeError, "Unexpected speaker step"):
                guard.change(20, target)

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
        values["L DSP1 Protection cd BDLOG_OVER_EXC_COUNT"] = 1
        values["L DSP1 Protection cd BDLOG_VMON_LOW_FLAG"] = 1
        word.return_value.__enter__.return_value.side_effect = lambda name: values.get(name, 0)
        with self.assertRaisesRegex(RuntimeError, "heartbeat"):
            status.snapshot()
        with patch.object(status, "heartbeat", side_effect=[1, 2, 3, 4] * 4):
            result = status.snapshot()
            self.assertEqual(result["state"], "running")
            self.assertEqual(result["channels"]["L"]["warnings"], [status.EXCURSION])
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
