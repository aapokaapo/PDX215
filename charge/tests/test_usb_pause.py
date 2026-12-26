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
        self.g['battery'] = Mock(side_effect=[(100, 80), (81, 80), (80, 80)])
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

    def test_no_extension(self):
        self.g['battery'].side_effect = [(81, 80), (80, 50)]
        self.g['cycle']()
        self.g['time'].sleep.assert_not_called()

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
        with self.assertRaises(RuntimeError):
            self.g['cycle']()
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
