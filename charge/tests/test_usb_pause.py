# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock


class Pause(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        script = Path(__file__).resolve().parents[2]/'fedora/pdx-usb-pause'
        self.g = runpy.run_path(str(script))['cycle'].__globals__
        for name in ('power', 'usb', 'bat', 'udc', 'icl', 'marker'):
            self.g[name] = base/name
        self.g['time'] = Mock()
        self.g['battery'] = Mock(side_effect=[(82, 80), (81, 80), (80, 80)])
        self.g['icl'].write_text('500000')
        self.g['udc'].mkdir()
        for path, text in {
            'udc/a/state': 'configured', 'udc/a/current_speed': 'high-speed',
            'usb/current_max': '900000', 'usb/current_now': '0',
            'usb/usb_type': '[SDP]', 'usb/online': '1', 'bat/temp': '310',
            'bat/health': 'Good', 'power/qcom-battmgr-wls/online': '0',
            'bat/device/sony_charge_care':
            'online=1 pause=1 verified=1 fresh=1 sent_mA=0 limit_uA=0 rc=0',
        }.items():
            (base/path).parent.mkdir(parents=True, exist_ok=True)
            (base/path).write_text(text)

    def test_limit(self):
        self.g['time'].sleep.side_effect = lambda _: self.assertEqual(self.g['read'](self.g['icl']), '0')
        self.g['cycle']()
        self.g['time'].sleep.assert_called_once_with(5)
        self.assertEqual(self.g['read'](self.g['icl']), '500000')
        self.assertFalse(self.g['marker'].exists())

    def test_setting_change(self):
        self.g['battery'].side_effect = [(82, 80), (80, 75), (79, 80)]
        self.g['cycle']()
        self.g['time'].sleep.assert_called_once_with(5)
        self.assertEqual(self.g['read'](self.g['icl']), '500000')

    def test_invalid_sample(self):
        self.g['battery'].side_effect = [(91, 80), ValueError()]
        with self.assertRaises(ValueError):
            self.g['cycle']()
        self.assertEqual(self.g['read'](self.g['icl']), '500000')

    def test_no_override(self):
        self.g['icl'].write_text('0')
        self.g['restore']()
        self.assertEqual(self.g['read'](self.g['icl']), '0')
        self.g['marker'].touch()
        self.g['icl'].write_text('100000')
        self.g['restore']()
        self.assertEqual(self.g['read'](self.g['icl']), '100000')

    def test_no_pd(self):
        (self.g['usb']/'usb_type').write_text('SDP [PD]')
        self.g['cycle']()
        self.assertFalse(self.g['marker'].exists())
        self.g['marker'].touch()
        self.g['icl'].write_text('0')
        with self.assertRaises(RuntimeError):
            self.g['restore']()
        self.assertEqual(self.g['read'](self.g['icl']), '0')

    def test_stop_post(self):
        self.g['marker'].touch()
        self.g['icl'].write_text('0')
        self.g['restore']()
        self.assertEqual(self.g['read'](self.g['icl']), '500000')

    def test_threshold_and_repeated_cycles(self):
        sleep = self.g['time'].sleep
        sleep.side_effect = lambda _: self.assertEqual(self.g['read'](self.g['icl']), '0')
        for limit in range(50, 101, 5):
            with self.subTest(limit=limit):
                below = (limit-1, limit)
                at = (limit, limit)
                for sample in (below, at):
                    self.g['battery'].side_effect = [sample]
                    self.g['cycle']()
                    sleep.assert_not_called()
                    self.assertFalse(self.g['marker'].exists())
                if limit == 100:
                    continue
                above = (limit+1, limit)
                for _ in range(2):
                    self.g['battery'].side_effect = [above, above, at]
                    self.g['cycle']()
                    sleep.assert_called_once_with(5)
                    sleep.reset_mock()
                    self.assertEqual(self.g['read'](self.g['icl']), '500000')
                    self.assertFalse(self.g['marker'].exists())

    def test_transient_usb_current(self):
        values = iter([1000, 0, 1000, 1000, 0])
        self.g['time'].sleep.side_effect = lambda _: (self.g['usb']/'current_now').write_text(str(next(values)))
        self.g['battery'].side_effect = [(99, 80)] * 6 + [(79, 80)]
        self.g['cycle']()
        self.assertEqual(self.g['time'].sleep.call_count, 5)
        self.assertEqual(self.g['read'](self.g['icl']), '500000')

    def test_persistent_current(self):
        (self.g['usb']/'current_now').write_text('450000')
        self.g['battery'].side_effect = [(99, 80)] * 4
        self.g['cycle']()
        self.assertEqual(self.g['time'].sleep.call_count, 3)
        self.assertEqual(self.g['read'](self.g['icl']), '500000')

    def test_unverified_pause(self):
        (self.g['bat']/'device/sony_charge_care').write_text('verified=0')
        self.g['cycle']()
        self.assertFalse(self.g['marker'].exists())
        self.g['time'].sleep.assert_not_called()

    def test_recover_before_new_cycle(self):
        self.g['marker'].touch()
        self.g['icl'].write_text('0')
        self.g['cycle']()
        self.g['battery'].assert_not_called()
        self.assertEqual(self.g['read'](self.g['icl']), '500000')
