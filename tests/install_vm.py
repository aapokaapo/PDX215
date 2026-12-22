# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the actual RAM installer against one disposable file, never a host device."""
import os
from pathlib import Path
import socket
import subprocess as sp
import tempfile
import time

from fedora import build, install, vm


def trial(folder, target, settings):
    root = folder/'empty'
    with root.open('xb') as f:
        f.truncate(8*1024**3 if target!='ufs' else 0)
    disk = vm.test_disk(root,target)
    if not disk.is_file() or disk.is_symlink():
        raise ValueError('Expected a disposable disk file')
    # Test the common factory layout of one partition in the native slot.
    # Both partitioned fixtures start at 4 MiB. USB exercises a bare drive.
    if target == 'microsd':
        sp.run(['sfdisk','--no-reread','--no-tell-kernel',disk],
               input='label: dos\nstart=8192, type=83\n',
               text=True,stdout=sp.DEVNULL,check=True)
    image = folder/'fedora.ext4'
    ram = folder/'initramfs.cpio.gz'
    log = vm.out/f'install-{target}.log'
    sock = folder/'port'
    command = [os.getenv('QEMU','qemu-system-aarch64'),'-machine','virt,gic-version=3',
               '-accel','tcg','-cpu','max','-m','6144','-smp','4','-nodefaults',
               '-nic','none','-display','none','-monitor','none','-no-reboot',
               '-serial','stdio','-device','virtio-rng-device',
               '-chardev',f'socket,id=link,path={sock},server=on,wait=off',
               '-device','virtio-serial-device','-device','virtserialport,chardev=link,nr=1,name=install',
               '-drive',f'if=none,id=root,format=raw,file={disk}',*vm.disk_devices(target),
               '-kernel',vm.kernel,'-initrd',ram,'-append',
               'console=ttyAMA0 panic=1 systemd.gpt_auto=0 systemd.zram=0 systemd.unit=poweroff.target systemd.firstboot=no']
    checksum = build.digest(image)
    key = (folder/'install-key').read_bytes()
    with log.open('wb') as out, sp.Popen(command,stdin=sp.DEVNULL,stdout=out,stderr=sp.STDOUT) as guest:
        try:
            with socket.socket(socket.AF_UNIX) as link, image.open('rb') as stream:
                for _ in range(600):
                    if guest.poll() is not None:
                        raise RuntimeError(f'Guest exited, see {log}')
                    if sock.exists():
                        break
                    time.sleep(.25)
                else:
                    raise RuntimeError(f'Guest not ready, see {log}')
                link.connect(str(sock))
                for _ in range(600):
                    if b'run make install' in log.read_bytes():
                        break
                    if guest.poll() is not None:
                        raise RuntimeError(f'Guest exited, see {log}')
                    time.sleep(.25)
                else:
                    raise TimeoutError(f'No installer prompt, see {log}')
                install.transfer(install.Serial(link.fileno()),stream,target,key,checksum,settings)
                guest.wait(timeout=3600)
            data = log.read_bytes()
            if b'Fedora installation complete' not in data or b'Power down' not in data:
                raise RuntimeError(f'Install failed, see {log}')
            # Read back the first-boot profile from the guest without a host mount.
            fs = disk
            if target in ('ufs','microsd'):
                fs = folder/'installed.ext4'
                sp.run(['dd',f'if={disk}',f'of={fs}','bs=4M','skip=1','count=1792',
                        'conv=sparse','status=none'],check=True)
            def read_profile(kind):
                path = f'/etc/NetworkManager/system-connections/xperia-{kind}.nmconnection'
                def debug(command):
                    return sp.check_output(['debugfs','-R',command+' '+path,fs],stderr=sp.DEVNULL)
                if b'Mode:  0600' not in debug('stat'):
                    raise RuntimeError(f'Missing or non-private {kind} profile')
                return debug('cat')

            mobile = settings['mode']=='mobile'
            wifi = read_profile('wifi')
            metric = b'route-metric=650' if mobile else b'route-metric=50'
            if metric not in wifi or b'key-mgmt=wpa-psk' not in wifi:
                raise RuntimeError('Missing Wi-Fi settings')
            if mobile:
                profile = read_profile('mobile')
                if any(field not in profile for field in (b'route-metric=50', b'home-only=true',
                                                         b'apn='+settings['apn'].encode())):
                    raise RuntimeError('Missing mobile settings')
            request = sp.check_output(['debugfs','-R','cat /etc/pdx-vpn-install',fs],
                                      stderr=sp.DEVNULL)
            expected = ''.join(app+'\n' for app in settings.get('vpns',[])).encode()
            if request != expected:
                raise RuntimeError('Unexpected VPN software request on installed root')
            print(f'Verified {target} installation and first-boot profiles on a disposable disk')
        finally:
            if guest.poll() is None:
                guest.kill()


if __name__=='__main__':
    os.umask(0o077)
    sp.run(['sha256sum','-c','SHA256SUMS'],cwd=build.dest,check=True)
    with tempfile.TemporaryDirectory(dir=vm.out) as folder:
        work=Path(folder)
        for name in ('fedora.ext4','initramfs.cpio.gz','install-key'):
            (work/name).symlink_to((build.dest/name).resolve(strict=True))
        target = (build.dest/'target').read_text().strip()
        profile = dict(mode='wifi',ssid='Xperia guest',password='temporary guest test')
        if target == 'ufs':
            profile.update(vpns=['zerotier','wireguard'])
        if target == 'usb':
            profile.update(mode='mobile',apn='provider.test')
        trial(work,target,profile)
