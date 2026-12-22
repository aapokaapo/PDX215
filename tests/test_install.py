# SPDX-License-Identifier: GPL-2.0-only
"""Host tests with a simulated serial peer. No phone or block device needed."""
from concurrent.futures import ThreadPoolExecutor
import hmac
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fedora import build, install


class Peer:
    def __init__(self, key):
        self.key = key
        self.messages = []
        self.nonce = 'ab'*32

    def write(self, data):
        self.messages.append(bytes(data))

    def line(self):
        if len(self.messages) == 1:
            client = self.messages[0].decode().strip()
            self.session = f'{client}:{self.nonce}:usb:testdigest'
            proof = hmac.digest(self.key, ('phone:'+self.session).encode(), 'sha256')
            return self.nonce+' '+proof.hex()
        if len(self.messages) == 2:
            signature, body = self.messages[1].decode().strip().split(' ', 1)
            message = 'install:'+self.session+':'+body
            if signature == hmac.digest(self.key,message.encode(),'sha256').hex():
                return 'READY'
            return 'REJECT'
        return 'VERIFIED'


class InstallerTests(unittest.TestCase):
    def test_sparse_transfer(self):
        peer = Peer(b'test')
        with patch.object(install, 'SIZE', 8), patch.object(install, 'BLOCK', 4):
            install.transfer(peer,io.BytesIO(b'abcd'+bytes(4)),'usb',b'test','testdigest',dict(mode='auto'))
        self.assertEqual(peer.messages[2:],[b'\1abcd',b'\0',b'!'])

    def test_wrong_peer_gets_no_profile(self):
        peer = Peer(b'wrong')
        with self.assertRaises(ValueError):
            install.transfer(peer,io.BytesIO(),'usb',b'test','testdigest',dict(mode='wifi'))
        self.assertEqual(len(peer.messages),1)

    def test_truncation_does_not_confirm(self):
        peer = Peer(b'test')
        with self.assertRaises(ValueError):
            install.transfer(peer,io.BytesIO(b'x'),'usb',b'test','testdigest',dict(mode='auto'))
        self.assertNotIn(b'!',peer.messages)

    def test_match_usb_build(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for i in range(2):
                dev=root/f'usb{i}'
                interface=dev/'interface'
                interface.mkdir(parents=True)
                tty=root/f'ttyACM{i}'
                tty.mkdir()
                (tty/'device').symlink_to(interface)
                for k,v in dict(idVendor='1d6b',idProduct='0104',serial=str(i),
                                product='Xperia Fedora installer').items():
                    (dev/k).write_text(v)
            self.assertIsNone(install.usb_device('other',root))
            self.assertEqual(install.usb_device('1',root),Path('/dev/ttyACM1'))
            (dev/'serial').write_text('0')
            with self.assertRaises(ValueError):
                install.usb_device('0',root)

    def test_network_input(self):
        with patch('builtins.input',side_effect=['mobile','provider.test','']):
            self.assertEqual(install.network(),dict(mode='mobile',apn='provider.test'))
        for answers in (['mobile','x\n[connection]'],['wifi',''],['other']):
            with patch('builtins.input',side_effect=answers),self.assertRaises(ValueError):
                install.network()

    def test_mobile_can_keep_local_wifi(self):
        with patch('builtins.input', side_effect=['mobile', 'provider.test', 'guest']), \
                patch('sys.stdin.isatty', return_value=True), \
                patch('getpass.getpass', return_value='testing only'):
            self.assertEqual(install.network(), dict(mode='mobile', apn='provider.test',
                                                     ssid='guest', password='testing only'))

    def test_ram_capacity_counts_entire_nonzero_blocks(self):
        with tempfile.TemporaryDirectory() as d, patch.multiple(
                build, BLOCK=4, SIZE=8, STAGING_LIMIT=4):
            path = Path(d)/'image'
            path.write_bytes(b'1234'+bytes(4))
            self.assertEqual(build.image_digest(path), build.digest(path))
            for bad in (b'1234', b'1234'+bytes(3)+b'x'):
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    build.image_digest(path)

    def test_terminal_transfer(self):
        # Exercise terminal setup, file checks, both prompts and a raw binary
        # transfer including control characters through a real pseudo-terminal.
        payload = bytes(range(256))*256
        image = payload + bytes(len(payload))
        key = bytes(32)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            files = {'target': b'usb\n', 'fedora.ext4': image, 'install-key': key,
                     'source.commit': Path('boot/kernel.commit').read_bytes()}
            for name, body in files.items():
                (root/name).write_bytes(body)
            (root/'install-key').chmod(0o600)
            (root/'SHA256SUMS').write_text(''.join(f'{build.digest(root/name)}  {name}\n'
                                                   for name in files))
            boot = root/'boot.img'
            boot.write_bytes(b'fixture')
            (root/'boot.img.sha256').write_text(build.digest(boot)+'  boot.img\n')
            checksum = build.digest(root/'fedora.ext4')
            master, slave = os.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)

            def phone():
                port = install.Serial(master)
                nonce = 'ab'*32
                session = f'{port.line()}:{nonce}:usb:{checksum}'
                proof = hmac.digest(key, ('phone:'+session).encode(), 'sha256').hex()
                port.write(f'{nonce} {proof}\n'.encode())
                signature, body = port.line().split(' ', 1)
                self.assertEqual(body, '{"mode":"auto","vpns":["zerotier","tailscale"]}')
                message = 'install:'+session+':'+body
                self.assertEqual(signature, hmac.digest(key,message.encode(),'sha256').hex())
                port.write(b'READY\n')
                expected = b'\1'+payload+b'\0'
                received = bytearray()
                while len(received)<len(expected):
                    received.extend(os.read(master,65536))
                self.assertEqual(received,expected)
                port.write(b'VERIFIED\n')
                self.assertEqual(os.read(master,1),b'!')

            with patch.multiple(install, dest=root, SIZE=len(image), BLOCK=len(payload)), \
                    patch.multiple(build, SIZE=len(image), BLOCK=len(payload)), \
                    patch.object(install, 'usb_device', return_value=Path(os.ttyname(slave))) as lookup, \
                    patch('sys.stdout', new_callable=io.StringIO) as output:
                with patch('builtins.input', return_value='INSTALL ufs'), self.assertRaises(ValueError):
                    install.main()
                lookup.assert_not_called()
                with ThreadPoolExecutor(1) as pool, patch('builtins.input', side_effect=['INSTALL usb','auto','1,3']):
                    peer = pool.submit(phone)
                    install.main()
                    peer.result(timeout=5)
                lookup.assert_called_once_with(image[1128:1144].hex())
                self.assertIn('awaiting confirmation',output.getvalue())

    def test_vpn_selection(self):
        names = ['zerotier', 'wireguard', 'tailscale']
        for mask in range(8):
            items = [i for i in range(3) if mask & (1<<i)]
            reply = ', '.join(str(i+1) for i in items)
            with patch('builtins.input', return_value=reply), patch('sys.stdout', new_callable=io.StringIO):
                self.assertEqual(install.choose_vpns(), [names[i] for i in items])
        for answers,want in [(['ALL'], names), (['none'], []),
                             (['1,4','all,2','--repo','ZeroTier 1 TAILSCALE'], [names[0],names[2]])]:
            with patch('builtins.input', side_effect=answers), patch('sys.stdout', new_callable=io.StringIO):
                self.assertEqual(install.choose_vpns(), want)
