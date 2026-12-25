# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch


class ClockTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.epoch = 1798204384
        self.raw = 1024462
        self.machine = 'a' * 32
        self.anchor = self.root / 'anchor'
        self.offset = self.root / 'offset'
        self.counter = self.root / 'since_epoch'
        self.alarm = self.root / 'wakealarm'
        self.alarm.write_text('')
        self.offset.write_text('0')
        self.counter.write_text(str(self.raw))
        (self.root / 'machine').write_text(self.machine)
        (self.root / 'name').write_text('rtc-pm8xxx test')
        self.clock = Mock()
        self.clock.time.return_value = self.epoch
        self.call = Mock()
        self.call.CalledProcessError = subprocess.CalledProcessError
        self.call.run.return_value = Mock(returncode=0, stdout='yes\n')
        funcs = runpy.run_path('fedora/pdx-rtc')
        self.run_clock = funcs['main']
        self.estimate = funcs['estimate']
        env = self.run_clock.__globals__
        ctx = patch.dict(env, RTC=self.root, STATE=self.anchor, MACHINE=self.root/'machine',
                         OFFSET=self.offset, time=self.clock, subprocess=self.call)
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_bad_anchor(self):
        for record in ('', 'x 100 200', self.machine+' x 20', self.machine+' -1 1720000000',
                       self.machine+' 123 432', self.machine+' 1 4294967295'):
            self.assertIsNone(self.estimate(record, self.machine, 1000))
        ok = f'{self.machine} {self.raw} {self.epoch}'
        self.assertIsNone(self.estimate(ok, self.machine, self.raw-1))
        self.assertIsNone(self.estimate(ok, self.machine, self.raw+91*86400))
        self.assertIsNone(self.estimate(ok, 'b'*32, self.raw))
        self.assertEqual(self.estimate(ok, self.machine, self.raw+81), self.epoch+81)

    def test_sync_and_reboot(self):
        def set_rtc(args, **kw):
            if args[0].endswith('timedatectl'):
                return Mock(returncode=0, stdout='yes')
            self.assertIn('--noadjfile', args)
            self.assertIn('--utc', args)
            self.assertIn('/dev/rtc0', args)
            self.offset.write_text(str(self.epoch-self.raw))
            self.counter.write_text(str(int(self.clock.time())))
        self.call.run.side_effect = set_rtc
        self.run_clock('sync')
        self.assertEqual(self.anchor.read_text().split(), [self.machine, str(self.raw), str(self.epoch)])
        self.offset.write_text('0')
        self.counter.write_text(str(self.raw+300))
        self.clock.time.return_value = self.epoch-3600
        self.clock.clock_settime.side_effect = lambda _, t: setattr(self.clock.time,'return_value',t)
        self.run_clock('restore')
        self.clock.clock_settime.assert_called_once_with(self.clock.CLOCK_REALTIME,self.epoch+300)
        self.assertEqual(int(self.counter.read_text()), self.epoch+300)
        self.clock.reset_mock()
        self.clock.time.return_value = self.epoch+600
        self.run_clock('restore')
        self.clock.clock_settime.assert_not_called()

    def test_legacy_and_alarm(self):
        self.offset.unlink()
        self.run_clock('sync')
        self.call.run.assert_not_called()
        self.offset.write_text('0')
        self.call.run.return_value.stdout = 'no'
        self.run_clock('sync')
        self.assertFalse(self.anchor.exists())
        self.call.run.return_value.stdout = 'yes'
        self.alarm.write_text('1001001')
        self.run_clock('sync')
        self.assertTrue(self.anchor.exists())
        self.assertEqual(self.call.run.call_count, 2)
        self.assertEqual(self.alarm.read_text(), '1001001')

    def test_bad_readback(self):
        with self.assertRaises(RuntimeError):
            self.run_clock('sync')
        self.assertFalse(self.anchor.exists())

    def test_alarm_busy(self):
        error = subprocess.CalledProcessError(1, 'hwclock', stderr=b'Device or resource busy')
        def retry(args, **kw):
            if self.call.run.call_count == 1:
                raise error
            self.counter.write_text(str(self.epoch))
        self.call.run.side_effect = retry
        self.run_clock.__globals__['sync_rtc']()
        self.assertEqual(self.call.run.call_count, 2)
        self.clock.sleep.assert_called_once_with(0.25)
        self.counter.write_text(str(self.raw))
        self.call.run.side_effect = error
        self.run_clock.__globals__['sync_rtc']()
        self.assertEqual(self.call.run.call_count, 5)
        self.call.run.side_effect = subprocess.CalledProcessError(1,'hwclock',stderr=b'I/O error')
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_clock.__globals__['sync_rtc']()
