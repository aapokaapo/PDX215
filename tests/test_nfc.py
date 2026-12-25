# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import errno
import runpy
import struct
import tempfile
import unittest

nfc = runpy.run_path(str(Path(__file__).resolve().parents[1]/'fedora/pdx-nfc'))
attr = nfc['attr']


def packet(kind, seq, body):
    return struct.pack('=IHHII', len(body)+16, kind, 0, seq, 0) + body


def event(index):
    return packet(45, 0, bytes([9, 1, 0, 0]) + attr(1, index))


class Socket:
    def __init__(self):
        self.queue = []
        self.commands = []
        self.powered = False
        self.mode = 'tag'
        self.group = None

    def sendto(self, data, peer):
        size, kind, flags, seq, _, cmd, _, _ = struct.unpack_from('=IHHIIBBH', data)
        assert size == len(data) and peer == (0, 0)
        if kind == 16:
            assert cmd == 3 and data[20:] == attr(2, b'nfc\0')
            group = attr(1, b'events\0') + attr(2, 19)
            body = bytes([1, 2, 0, 0]) + attr(1, b'-\0') + attr(7, attr(1, group))
        else:
            assert kind == 45 and data[20:28] == attr(1, 3)
            self.commands.append(cmd)
            body = bytes(4)
            if cmd == 1:
                body = bytes([1, 1, 0, 0]) + attr(1, 3) + attr(3, 0xfe) + attr(12, bytes([self.powered]))
            elif cmd == 8:
                assert flags == 0x301
                if self.mode == 'empty':
                    kind = 3
                else:
                    body = bytes([8, 1, 0, 0]) + attr(3, 0x10) + attr(4, 1)
            else:
                assert flags == 5
                kind = 2
                if cmd == 2:
                    self.powered = True
                elif cmd == 3:
                    self.powered = False
                elif cmd == 6:
                    assert data[28:] == attr(13, 0xde) and self.group == (270, 1, 19)
                    self.queue.append((event(3), (77, 0)))
                    self.queue.append((event(4), (0, 0)))
                    if self.mode in ('tag', 'empty'):
                        self.queue.append((event(3), (0, 0)))
                    if self.mode == 'error':
                        body = struct.pack('=i', -errno.EIO)
                else:
                    assert cmd == 7
        self.queue.append((packet(kind, seq, body), (0, 0)))
        if cmd == 6 and self.mode == 'late':
            self.queue.append((event(3), (0, 0)))

    def setsockopt(self, *args):
        self.group = args

    def settimeout(self, seconds):
        assert 0 < seconds <= 15

    def recvfrom(self, size):
        if not self.queue:
            raise TimeoutError
        return self.queue.pop(0)


class Tests(unittest.TestCase):
    def setUp(self):
        self.sock = Socket()
        self.reader = nfc['Reader'](self.sock, 3)

    def test_device_selection(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            node = root/'firmware/devicetree/base'/nfc['NODE']
            node.mkdir(parents=True)
            (node/'compatible').write_bytes(b'nxp,nxp-nci-i2c\0')
            for index in (0, 3, 5):
                dev = root/f'class/nfc/nfc{index}/device'
                dev.mkdir(parents=True)
                if index:
                    (dev/'of_node').symlink_to(node)
                if index == 3:
                    self.assertEqual(nfc['controller'](root), 3)
                else:
                    with self.assertRaises(RuntimeError):
                        nfc['controller'](root)

    def test_early_and_late_tag(self):
        for mode in ('tag', 'late'):
            self.sock.mode = mode
            self.sock.commands.clear()
            self.assertTrue(self.reader.scan(1))
            self.assertEqual(self.sock.commands, [1, 2, 1, 6, 8, 3])
            self.assertFalse(self.sock.powered)

    def test_busy_reader(self):
        self.sock.powered = True
        with self.assertRaises(RuntimeError):
            self.reader.scan(1)
        self.assertEqual(self.sock.commands, [1])

    def test_driver_error_reported_as_empty_discovery(self):
        self.sock.mode = 'empty'
        with self.assertRaisesRegex(RuntimeError, 'without a confirmed'):
            self.reader.scan(1)
        self.assertFalse(self.sock.powered)

    def test_timeout_and_unrelated_events(self):
        self.sock.mode = 'timeout'
        self.assertFalse(self.reader.scan(1))
        self.assertEqual(self.sock.commands, [1, 2, 1, 6, 7, 3])

    def test_failed_poll(self):
        self.sock.mode = 'error'
        with self.assertRaises(OSError) as exc:
            self.reader.scan(1)
        self.assertEqual(exc.exception.errno, errno.EIO)
        self.assertFalse(self.sock.powered)
