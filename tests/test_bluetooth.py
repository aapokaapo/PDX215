# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch

bt = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'fedora/pdx-bluetooth'))


class BluetoothTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / 'address'
        self.compatible = self.root / 'of_node/compatible'
        self.compatible.parent.mkdir()
        self.compatible.write_bytes(b'qcom,wcn6855-bt\0')
        (self.root / 'bluetooth/hci3').mkdir(parents=True)
        self.call = Mock()
        context = patch.dict(bt['configure'].__globals__, management=self.call,
                             time=Mock())
        context.start()
        self.addCleanup(context.stop)

    def test_existing_controller(self):
        self.call.return_value = 'missing options: \n'
        bt['configure'](self.root, self.state)
        self.call.assert_called_once_with('3', 'config')
        self.assertFalse(self.state.exists())

    def test_wrong_device(self):
        self.compatible.write_bytes(b'other\0')
        bt['configure'](self.root, self.state)
        self.call.assert_not_called()

    def test_stable_and_confirmed(self):
        value = bt['address'](self.state)
        self.assertRegex(value, r'^02(:[0-9A-F]{2}){5}$')
        self.call.side_effect = ['', 'missing options: public-address \n',
                                 '', '', 'addr ' + value + ' version 11']
        bt['configure'](self.root, self.state)
        self.call.assert_any_call('3', 'public-addr', value)
        self.assertEqual(value, bt['address'](self.state))

    def test_invalid_state(self):
        for value in ('00:00:00:00:00:00', 'FF:FF:FF:FF:FF:FF', 'garbage'):
            self.state.write_text(value)
            with self.assertRaises(ValueError):
                bt['address'](self.state)

    def test_missing_firmware(self):
        self.call.return_value = ''
        with self.assertRaises(RuntimeError):
            bt['configure'](self.root, self.state)
        self.assertFalse(self.state.exists())

    def test_unconfirmed(self):
        self.call.return_value = 'missing options: public-address \n'
        with self.assertRaises(RuntimeError):
            bt['configure'](self.root, self.state)
