# SPDX-License-Identifier: GPL-2.0-only
"""Host checks. Never open a PCM or mixer."""
from concurrent.futures import Future
from io import BytesIO
import struct
import unittest
from unittest.mock import patch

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

    def test_word(self):
        for raw, expected in (("0x00,0x05,0x00,0x16", 327702), ("0x00", None),
                              ("0xff,0xff,0xff,0xff", None), ("", None)):
            with self.subTest(raw=raw), patch.object(probe, "control", return_value=raw):
                if expected is None:
                    with self.assertRaises(RuntimeError):
                        probe.word("field")
                else:
                    self.assertEqual(probe.word("field"), expected)

    @patch.object(probe, "check_route")
    def test_guards(self, route):
        def normal(key):
            if key.endswith("CAL_SET_STATUS"):
                return 2
            return int(key.endswith("HALO_HEARTBEAT"))

        with patch.object(probe, "word", side_effect=normal):
            previous = probe.sample(None)
            with self.assertRaisesRegex(RuntimeError, "heartbeat"):
                probe.sample(previous)
        for side in "LR":
            for fault in (*probe.FAULTS, "CAL_SET_STATUS"):
                key = side + " DSP1 Protection cd " + fault
                with self.subTest(key=key), patch.object(
                        probe, "word", side_effect=lambda k, fault_key=key: 1 if k == fault_key else normal(k)):
                    with self.assertRaises(RuntimeError):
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
