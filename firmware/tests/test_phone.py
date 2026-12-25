# SPDX-License-Identifier: GPL-2.0-only
"""Offline checks for Android onboarding. No device or network required."""

import gzip
import struct
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from firmware import phone


class Android(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.device = self.root / "android"

    def test_duplicate_firmware(self):
        manifest = self.root / "firmware.sha256"
        with patch.object(phone, "HERE", self.root):
            for other in ("0", "1"):
                manifest.write_text("0"*64+"  test.bin\n"+other*64+"  test.bin\n")
                with self.assertRaisesRegex(ValueError, "Duplicate firmware path"):
                    next(phone.firmware())

    @patch.object(subprocess, "check_output")
    def test_select_authorized_device(self, read):
        for devices in (
            "",
            "one\tunauthorized",
            "one\toffline",
            "one\tdevice\ntwo\tdevice",
        ):
            read.return_value = "List of devices attached\n" + devices
            with self.assertRaises(ValueError):
                phone.adb_command(None)
        self.assertEqual(phone.adb_command("two"), ["adb", "-s", "two", "shell", "-T"])
        read.return_value = "one\tdevice\n"
        self.assertEqual(phone.adb_command(None), phone.adb_command("one"))
        with self.assertRaises(ValueError):
            phone.adb_command("other")

    @patch.object(phone, "run", return_value=b"other")
    def test_wrong_model_stops_before_file_read(self, run):
        with self.assertRaises(ValueError):
            phone.collect([], True, True, self.root)
        run.assert_called_once_with([], "getprop ro.product.model")
        self.assertFalse(self.device.exists())

    @patch.object(
        phone, "run", side_effect=[b"XQ-BC52\n", b"13", b"61.2.A.0.472A", b"NONE"]
    )
    def test_locked_android_without_config(self, run):
        phone.collect([], True, False, self.root)
        self.assertIn("XQ-BC52", (self.device / "device.txt").read_text())
        self.assertNotIn("running.config", (self.device / "SHA256SUMS").read_text())
        self.assertIn("/proc/config.gz", run.call_args.args[1])

    @patch.object(phone, "run")
    def test_read_denied_is_different_from_disconnect(self, run):
        run.side_effect = subprocess.CalledProcessError(44, "head")
        self.assertIsNone(phone.read_first([], ["/proc/config.gz"]))
        run.side_effect = subprocess.CalledProcessError(1, "adb")
        with self.assertRaises(subprocess.CalledProcessError):
            phone.read_first([], ["/proc/config.gz"])

    @patch.object(phone, "identify", return_value=b"model=XQ-BC52\n")
    @patch.object(phone, "read_first")
    def test_config_comparison(self, read, identify):
        config = b"CONFIG_ARM64=y\n"
        read.return_value = gzip.compress(config)
        phone.collect([], True, False, self.root)
        self.assertEqual((self.device / "running.config").read_bytes(), config)
        read.return_value = gzip.compress(b"CONFIG_ARM=y\n")
        with self.assertRaises(ValueError):
            phone.collect([], True, False, self.root)
        self.assertFalse((self.device / "SHA256SUMS").exists())

    @patch.object(phone, "identify", return_value=b"model=XQ-BC52\n")
    @patch.object(phone, "read_first", return_value=None)
    @patch.object(
        phone, "firmware", return_value=[("test.bin", phone.digest(b"expected"))]
    )
    def test_missing_and_modified_firmware(self, *mocks):
        for content in (None, b"wrong"):
            with (
                patch.object(phone, "read_firmware", return_value=content),
                self.assertRaises(ValueError),
            ):
                phone.collect([], True, True, self.root)
            self.assertFalse(
                (self.device / "bundle" / "lib/firmware/test.bin").exists()
            )
            self.assertNotIn(
                "test.bin", (self.device / "bundle" / "SHA256SUMS").read_text()
            )

    def test_manifest(self):
        items = list(phone.firmware())
        self.assertEqual(len(items), 17)
        self.assertEqual(len(dict(items)), len(items))

    def test_overflow_in_split_image(self):
        meta = bytearray(52 + 5 * 32)
        meta[:6] = b"\x7fELF\x01\x01"
        struct.pack_into("<I", meta, 28, 52)
        struct.pack_into("<HH", meta, 42, 32, 5)
        struct.pack_into("<4I", meta, 56, phone.LIMIT, 0, 0, 1)
        with self.assertRaisesRegex(ValueError, "extent"):
            phone.split_image("ipa_fws", lambda *_: meta)

    @patch("sys.argv", ["phone.py", "--build"])
    @patch.dict("os.environ", {"PDX_CONFIG": "/untrusted"})
    @patch("os.umask")
    @patch.object(phone, "adb_command", return_value=["adb"])
    @patch.object(phone, "collect")
    @patch.object(subprocess, "run")
    def test_build_ignores_android_configuration(self, build, collect, *_):
        phone.main()
        self.assertEqual(collect.call_args.args[:3], (["adb"], True, False))
        self.assertEqual(build.call_args.args[0], [phone.HERE.parent / "scripts/fetch-kernel.sh", "kernel"])
        self.assertNotIn("PDX_CONFIG", build.call_args.kwargs["env"])

    def test_speaker_pair_import(self):
        manifest = phone.speaker_firmware()
        self.assertEqual(len(manifest), 4)
        for side in 'lr':
            for ext in ('bin','wmfw'):
                dest = f'cirrus/cs35l41-dsp1-spk-prot-sony-pdx215-{side}.{ext}'
                self.assertEqual(manifest[dest][0], f'{side.upper()}-cs35l41-dsp1-spk-prot.{ext}')
        fake = {name:(src,phone.digest(src.encode())) for name,(src,_) in manifest.items()}
        with patch.object(phone, 'speaker_firmware', return_value=fake), patch.object(
                phone, 'read_firmware', side_effect=lambda cmd, android, src: src.encode()):
            self.assertEqual(set(phone.read_speakers([], True)), set(manifest))
            self.assertEqual(phone.read_speakers([], False), {})
        with patch.object(phone, 'read_firmware', return_value=None):
            self.assertEqual(phone.read_speakers([], True), {})
