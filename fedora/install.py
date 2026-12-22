# SPDX-License-Identifier: GPL-2.0-only
"""Send only the paired Fedora image to a RAM installer over USB CDC ACM."""
import fcntl
import getpass
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import select
import stat
import subprocess
import sys
import termios
import time
import tty

from fedora.build import BLOCK, SIZE, dest, image_digest


def wifi(ssid):
    if not 1 <= len(ssid.encode()) <= 32:
        raise ValueError('SSID must be 1–32 bytes')
    if not sys.stdin.isatty():
        raise ValueError('Enter the Wi-Fi password in a private terminal')
    password = getpass.getpass('WPA2 Personal passphrase: ')
    if not re.fullmatch('[ -~]{8,63}', password):
        raise ValueError('Expected 8–63 printable ASCII characters')
    return dict(ssid=ssid, password=password)


def network():
    mode = input('Preferred network [wifi/mobile/ethernet/auto] (wifi): ').strip().lower() or 'wifi'
    if mode == 'wifi':
        return dict(mode=mode, **wifi(input('Wi-Fi SSID: ')))
    if mode == 'mobile':
        print('Experimental. Requires separately provisioned Sony modem services and a working SIM.')
        print('Automatic home-network data may incur charges.')
        apn = input('Home network APN: ').strip()
        if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]{0,99}', apn):
            raise ValueError('Invalid APN')
        ssid = input('Fallback Wi-Fi SSID for local access (Enter to skip): ')
        return dict(mode=mode, apn=apn, **(wifi(ssid) if ssid else {}))
    if mode in ('ethernet', 'auto'):
        return dict(mode=mode)
    raise ValueError('Unknown network preference')


VPN_APPS = ('ZeroTier', 'WireGuard', 'Tailscale')


def choose_vpns():
    print('Optional VPN software')
    for index, name in enumerate(VPN_APPS, 1):
        print(f'  {index}. {name}')
    print('Fedora downloads selected packages on first boot. Mobile data charges may apply.')
    print('ZeroTier and Tailscale use their vendor repositories. No VPN networks are joined.')
    choices = {str(i): name.lower() for i, name in enumerate(VPN_APPS, 1)}
    choices.update({name.lower(): name.lower() for name in VPN_APPS})
    while True:
        reply = input('Choose all, none, or numbers/names such as 1,3 [none]: ').strip().lower()
        if reply in ('', 'none'):
            return []
        if reply == 'all':
            return [name.lower() for name in VPN_APPS]
        items = re.split(r'[,\s]+', reply)
        if all(item in choices for item in items):
            return list(dict.fromkeys(choices[item] for item in items))
        print('Invalid selection. Use all, none, or one or more items from the list.')


def usb_device(serial, root=Path('/sys/class/tty')):
    devices = []
    for path in root.glob('ttyACM*'):
        for parent in (path/'device').resolve().parents:
            if not (parent/'idVendor').exists():
                continue
            def attr(name):
                return (parent/name).read_text().strip() if (parent/name).is_file() else ''
            if (attr('idVendor'), attr('idProduct'), attr('product'), attr('serial')) == (
                    '1d6b', '0104', 'Xperia Fedora installer', serial):
                devices.append(Path('/dev')/path.name)
            break
    if len(devices) > 1:
        raise ValueError('Multiple installers for this build')
    return devices[0] if devices else None


class Serial:
    def __init__(self, fd):
        self.fd = fd

    def write(self, data):
        data = memoryview(data)
        while data:
            if not select.select([], [self.fd], [], 90)[1]:
                raise TimeoutError('USB stalled')
            try:
                n = os.write(self.fd, data[:65536])
            except BlockingIOError:
                continue
            if not n:
                raise EOFError('USB disconnected')
            data = data[n:]

    def line(self):
        data = bytearray()
        while len(data) < 256:
            if not select.select([self.fd], [], [], 180)[0]:
                raise TimeoutError('No response from installer')
            try:
                b = os.read(self.fd, 1)
            except BlockingIOError:
                continue
            if not b:
                raise EOFError('USB disconnected')
            if b == b'\n':
                return data.decode('ascii')
            data.extend(b)
        raise ValueError('Unexpected response')


def transfer(port, image, target, key, checksum, settings):
    client = secrets.token_hex(32)
    port.write((client+'\n').encode())
    nonce, proof = port.line().split()
    if not re.fullmatch('[0-9a-f]{64}', nonce):
        raise ValueError('Invalid challenge')
    session = f'{client}:{nonce}:{target}:{checksum}'
    def mac(message):
        return hmac.digest(key, message.encode(), 'sha256').hex()
    if not hmac.compare_digest(proof, mac('phone:'+session)):
        raise ValueError('Phone and installation files do not match')
    body = json.dumps(settings, separators=(',', ':'))
    signature = mac('install:'+session+':'+body)
    port.write(f'{signature} {body}\n'.encode())
    if port.line() != 'READY':
        raise ValueError('Request rejected')
    empty = bytes(BLOCK)
    for pos in range(0, SIZE, BLOCK):
        chunk = image.read(BLOCK)
        if len(chunk) != BLOCK:
            raise ValueError('Truncated Fedora image')
        port.write(b'\x00' if chunk == empty else b'\x01'+chunk)
        if (pos+BLOCK) % (256*BLOCK) == 0:
            print(f'Transferred {(pos+BLOCK)//BLOCK} / {SIZE//BLOCK} MiB', flush=True)
    if image.read(1) or port.line() != 'VERIFIED':
        raise ValueError('Image was not verified in RAM')
    port.write(b'!')


def main():
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS','boot.img.sha256'], cwd=dest, check=True)
    if (dest/'source.commit').read_bytes() != Path('boot/kernel.commit').read_bytes():
        raise ValueError('Source revision mismatch')
    key_path = dest/'install-key'
    if key_path.stat().st_mode & 0o077:
        raise ValueError('Install key must be private')
    key = key_path.read_bytes()
    target = (dest/'target').read_text().strip()
    image = dest/'fedora.ext4'
    if len(key)!=32 or target not in ('ufs','microsd','usb') or image.stat().st_size != SIZE:
        raise ValueError('Invalid build')
    with image.open('rb') as stream:
        stream.seek(1128)
        serial = stream.read(16).hex()
    checksum = image_digest(image)
    print('Destination:', {'ufs':'internal UFS userdata (erases Android data)',
                           'microsd':'native microSD', 'usb':'external USB drive'}[target])
    print('The confirmed destination will be overwritten. Back up your files first.')
    if input(f'Type INSTALL {target} to continue: ') != 'INSTALL '+target:
        raise ValueError('Cancelled')
    settings = network()
    selected = choose_vpns()
    if selected:
        settings['vpns'] = selected
    print('VPN software:', ', '.join(n for n in VPN_APPS if n.lower() in selected) or 'none')
    print('Waiting for the matching Xperia installer on USB…', flush=True)
    for _ in range(120):
        dev = usb_device(serial)
        if dev:
            break
        time.sleep(1)
    else:
        raise TimeoutError('Matching installer not found. Check the cable and paired boot image.')
    with dev.open('r+b', buffering=0) as f, image.open('rb') as stream:
        if not stat.S_ISCHR(os.fstat(f.fileno()).st_mode):
            raise ValueError('Expected USB serial device')
        fcntl.ioctl(f.fileno(),termios.TIOCEXCL)
        tty.setraw(f.fileno())
        os.set_blocking(f.fileno(), False)
        transfer(Serial(f.fileno()),stream,target,key,checksum,settings)
        termios.tcdrain(f.fileno())
    print('Image verified in phone RAM. Installation is awaiting confirmation on the phone.')
    if target=='usb':
        print('Replace the computer cable with the intended USB drive now.')
    print('Check the destination on screen, then press and release Volume Up to erase it.')
    print('Wait for Fedora to start. Do not remove the destination or disconnect power.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, EOFError, OSError, subprocess.CalledProcessError, KeyboardInterrupt) as error:
        sys.exit(f'Installation stopped. {error}')
