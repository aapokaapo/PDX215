# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic factory records only. Never open a real block device."""
from pathlib import Path
import stat
import struct
import unittest
from unittest.mock import patch, Mock

from fedora import pdx_ta as ta


class SpeakerFactory(unittest.TestCase):
    def records(self, left, right):
        data = bytearray(2*ta.BLOCK)
        for side, resistance, base in zip("LR", (left, right), (0, ta.BLOCK)):
            struct.pack_into('<I', data, base, ta.MAGIC)
            for i, (unit, word) in enumerate(zip(ta.CAL_UNITS[side], (resistance, 1, resistance+1))):
                struct.pack_into('<5I', data, base+12+i*20, unit, 4, ta.MAGIC, 0, word)
        return data

    def test_records_follow_phone(self):
        for left, right in ((999, 1100), (6001, 5088)):
            data = self.records(left, right)
            def read(n, pos):
                return bytes(data[pos:pos+n])
            fields = {k: read(n, pos) for k,(pos,n) in ta.index_units(read, ta.SIZES['speakers']).items()}
            pair = ta.calibration_words(fields)
            for side, expected in zip("LR", (left,right)):
                self.assertEqual(pair[side]['CAL_R'], struct.pack('>I', expected))
            fields[4711] = bytes(4)
            with self.assertRaises(ValueError):
                ta.calibration_words(fields)
            struct.pack_into('<4I', data, 72, 4703, 4, ta.MAGIC, 0)
            with self.assertRaises(RuntimeError):
                ta.index_units(read, ta.SIZES['speakers'])

    def test_ufs_layout_not_drive_letter(self):
        for bus, lun, disk, good in [('1d84000.ufshc', 0, 'sdb', True),
                                     ('1d84000.ufshc', 1, 'sda', False),
                                     ('a600000.usb', 0, 'sda', False)]:
            path = Path(f'/sys/devices/platform/soc@0/{bus}/host2/target2:0:0/2:0:0:{lun}/block/{disk}/{disk}1')
            attrs = {'removable':'0', 'logical_block_size':'4096', 'partition':'1'}
            with patch.object(Path, 'resolve', return_value=path), patch.object(
                    Path, 'read_text', lambda p: attrs[p.name]):
                if good:
                    ta.internal_ta(path)
                    attrs['removable'] = '1'
                with self.assertRaises(RuntimeError):
                    ta.internal_ta(path)

    def test_writable_ta_never_read(self):
        with patch.object(ta, 'partition', return_value=(Path('/dev/fake'), 7)), \
             patch('os.open', return_value=90) as op, patch('os.close'), \
             patch('os.fstat', return_value=Mock(st_mode=stat.S_IFBLK, st_rdev=7)), \
             patch('os.lseek', return_value=8388608), patch('fcntl.ioctl', return_value=bytes(4)), \
             patch('os.pread') as read, self.assertRaises(RuntimeError):
            ta.read_factory('speakers')
        self.assertEqual(op.call_args.args[1] & ta.os.O_ACCMODE, ta.os.O_RDONLY)
        read.assert_not_called()
