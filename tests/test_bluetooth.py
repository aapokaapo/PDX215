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

    def test_delayed_uart(self):
        board = self.root / 'board'
        board.write_bytes(b'sony,pdx215-generic\0qcom,sm8350\0')
        wrong = self.root / 'serial0-0/of_node'
        wrong.mkdir(parents=True)
        (wrong / 'compatible').write_bytes(b'other\0')
        port = self.root / 'serial12-1'
        def appear(delay):
            (port / 'of_node').mkdir(parents=True)
            (port / 'of_node/compatible').write_bytes(self.compatible.read_bytes())
        bt['find_uart'].__globals__['time'].sleep.side_effect = appear
        self.assertEqual(bt['find_uart'](self.root, board), port)
        (wrong / 'compatible').write_bytes(self.compatible.read_bytes())
        with self.assertRaisesRegex(RuntimeError, 'Ambiguous'):
            bt['find_uart'](self.root, board)
        self.call.assert_not_called()

    def test_missing_uart(self):
        board = self.root / 'board'
        self.assertIsNone(bt['find_uart'](self.root, board))
        board.write_bytes(b'sony,pdx215-generic-other\0')
        self.assertIsNone(bt['find_uart'](self.root, board))
        board.write_bytes(b'sony,pdx215-generic\0linux,dummy-virt\0')
        self.assertIsNone(bt['find_uart'](self.root, board))
        board.write_bytes(b'sony,pdx215-generic\0qcom,sm8350\0')
        with self.assertRaisesRegex(RuntimeError, 'did not appear'):
            bt['find_uart'](self.root, board)
        self.call.assert_not_called()
