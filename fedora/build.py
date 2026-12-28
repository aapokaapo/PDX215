# SPDX-License-Identifier: GPL-2.0-only
"""Create a checked Fedora filesystem and the matching ARM64 initramfs."""
import fcntl
import gzip
import hashlib
import lzma
import os
from pathlib import Path
import secrets
import shutil
import subprocess as sp
import tarfile
import tempfile
import uuid

from firmware.phone import firmware, speaker_firmware
from fedora import vm

# Wire format and tmpfs capacity shared with the ARM64 installer.
BLOCK = 1024**2
SIZE = 7 * 1024**3
STAGING_LIMIT = 4 * 1024**3

root = Path('out')
build = vm.bundle
host = root/'host'
dest = root/'phone'
bundle = root/'device/android/bundle'
inputs = {
    'fedora/ucm2': 'Xperia-PDX215.conf Xperia-PDX215-HiFi.conf',
    'dashboard': 'pdx-dashboard dashboard-languages.tsv pdx-touch 90-pdx-dashboard.rules',
    'fedora': 'pdx-status-led pdx-airplane pdx-low-battery pdx-usb-pause pdx-nfc pdx-rtc pdx-alsa pdx-alsa.conf 90-alsa-restore.rules pdx-bluetooth pdx-wifi-share pdx-install-vpn pdx-wifi pdx-routing.conf speaker_status.py pdx-speaker-volume pdx_ta.py pdx-speaker-calibration 51-pdx-audio.conf',
    'systemd': ('grub-boot-success.conf pdx-rtc@.service pdx-rtc-sync.timer pdx-rtc-restore.conf pdx-alsa@.service pdx-keys.conf pdx-keys.service pdx-poweroff.service pdx-poweroff.path '
                'pdx-status-led.service pdx-touch.service pdx-thermal.service pdx-low-battery.service pdx-airplane.service pdx-usb-pause.service pdx-usb-pause.timer pdx-install-vpn.service dashboard.conf '
                'pdx-speaker-calibration.service pdx-bluetooth.service pdx-wifi.service pdx-network-labels.service'),
    'mkosi.extra/etc': 'pdx-idle.conf',
    'mkosi.extra/etc/systemd/system.conf.d': 'pdx-watchdog.conf',
    'mkosi.extra/usr/bin': 'pdx-led',
    'boot': 'brightness.sh pdx-keys.sh',
}


def digest(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def image_digest(path):
    """Reject images that cannot fit in the phone's staging tmpfs before packaging."""
    if path.stat().st_size != SIZE:
        raise ValueError('Unexpected Fedora image size')
    total = 0
    empty = bytes(BLOCK)
    h = hashlib.sha256()
    with path.open('rb') as stream:
        while chunk := stream.read(BLOCK):
            h.update(chunk)
            if chunk != empty:
                total += BLOCK
                if total > STAGING_LIMIT:
                    raise ValueError('Fedora image exceeds installer RAM capacity')
    return h.hexdigest()


def verify_firmware(directory):
    # Recheck the project hashes, even for an existing import. Never carry a
    # device report, SSH identity, arbitrary extra files or calibration data.
    files={}
    for name,expected in firmware():
        path=directory/name
        if not path.is_file() or path.is_symlink() or digest(path)!=expected:
            raise ValueError(f'Provide matching firmware for {name}')
        files[name]=path
    optional = speaker_firmware()
    if any((directory/name).exists() or (directory/name).is_symlink() for name in optional):
        for name, (_, expected) in optional.items():
            path = directory/name
            if not path.is_file() or path.is_symlink() or digest(path) != expected:
                raise ValueError(f'Incomplete or mismatched speaker firmware: {name}')
            files[name] = path
    else:
        print('Speaker firmware absent. Internal speakers will stay disabled.')
    return files


def selected_target():
    target = os.environ.get('TARGET','ufs').lower()
    if target not in ('ufs','microsd','usb'):
        raise ValueError('Choose TARGET=ufs (default), TARGET=microsd or TARGET=usb')
    return target


def public_key():
    source = os.environ.get('SSH_PUBLIC_KEY')
    if not source:
        return None
    data = Path(source).read_bytes().strip()
    if (len(data)>16384 or b'\n' in data or b'\r' in data or b'\0' in data or
            not data.startswith((b'ssh-', b'ecdsa-', b'sk-'))):
        raise ValueError('SSH_PUBLIC_KEY must contain one OpenSSH public key')
    sp.run(['ssh-keygen','-lf','-'],input=data+b'\n',check=True,stdout=sp.DEVNULL)
    return data+b'\n'


def make_overlay(work, files, password, key):
    hashed=sp.check_output(['openssl','passwd','-6','-stdin'],input=password+'\n',text=True)
    (work/'admin.hash').write_text('admin:'+hashed)
    overlay=work/'overlay.tar'
    with tarfile.open(overlay,'w') as archive:
        for directory,names in inputs.items():
            for name in names.split():
                archive.add(Path(directory)/name,name)
        for name in ('dashboard-blit.so','pdx-keys','pdx-device'):
            archive.add(host/name,name)
        for name,source in files.items():
            archive.add(source,'firmware/'+name)
        wlan='ath11k/WCN6855/hw1.1/'
        manifest=''.join(f'{expected}  {name[len(wlan):]}\n'
                         for name,expected in firmware() if name.startswith(wlan))
        if not manifest:
            raise ValueError('Missing Wi-Fi firmware manifest')
        (work/'wifi.sha256').write_text(manifest)
        archive.add(work/'wifi.sha256','wifi.sha256')
        archive.add(work/'admin.hash','admin.hash')
        if key:
            (work/'admin.pub').write_bytes(key)
            archive.add(work/'admin.pub','admin.pub')
    return overlay


def early_firmware(image, directory):
    # The built-in QCA UART requests these before Fedora mounts its root.
    # Extract from the DNF-provisioned filesystem, never the build host.
    for name in ('regulatory.db', 'regulatory.db.p7s',
                 'qca/wcnhpbtfw10.tlv.xz', 'qca/wcnhpnv10.bin.xz'):
        target = directory / name
        target.parent.mkdir(exist_ok=True, parents=True)
        vm.run('debugfs', '-R', f'dump /usr/lib/firmware/{name} {target}', image)
        # debugfs may return success for a missing file.
        if not target.is_file() or not target.stat().st_size:
            raise ValueError(f'Missing or empty early firmware: {name}')
        if name.endswith('.xz') and not lzma.decompress(target.read_bytes()):
            raise ValueError(f'Empty decompressed firmware: {name}')


def make_ramdisk(work,files,identity,medium):
    tmp=work/'initramfs'
    tmp.mkdir()
    for name in ('proc','dev','sys','lib','newroot','stage'):
        (tmp/name).mkdir()
    shutil.copy(host/'init',tmp/'init')
    shutil.copy(host/'installer',tmp/'installer')
    (work/'install-key').write_bytes(secrets.token_bytes(32))
    shutil.copy(work/'install-key',tmp/'install-key')
    (tmp/'root-sha256').write_text(image_digest(work/'fedora.ext4')+'\n')
    (tmp/'root-id').write_bytes(identity.bytes)
    (tmp/'root-target').write_text(medium+'\n')
    for name in ('qcom-refgen-regulator','pdx-display-boot','cirrus_cs40l2x'):
        module=name+'.ko'
        shutil.copy(build/'modules'/module,tmp/'lib'/module)
    early_firmware(work/'fedora.ext4',tmp/'lib/firmware')
    for name,path in files.items():
        if name.startswith('cirrus/'):
            continue  # Speaker DSP firmware is needed only after switch-root.
        target=tmp/'lib/firmware'/name
        target.parent.mkdir(exist_ok=True,parents=True)
        shutil.copy(path,target)
    names=''.join(str(p.relative_to(tmp))+'\n' for p in sorted(tmp.rglob('*')))
    raw=sp.check_output(['cpio','-o','--quiet','-H','newc','--owner=0:0'],cwd=tmp,input=names.encode())
    ram=work/'initramfs.cpio.gz'
    ram.write_bytes(gzip.compress(raw,compresslevel=6,mtime=0))
    return ram


def prepare():
    os.umask(0o077)
    target = selected_target()
    key = public_key()
    print('Fedora installation target:',target,flush=True)
    dest.mkdir(exist_ok=True)
    files=verify_firmware(Path(os.getenv('FIRMWARE') or bundle/'lib/firmware'))
    vm.run('sha256sum','--quiet','-c','SHA256SUMS',cwd=build)
    if (build/'source.commit').read_bytes()!=Path('boot/kernel.commit').read_bytes() or (
            build/'kernel.version').read_bytes()!=(vm.board/'kernel.version').read_bytes():
        raise ValueError('wrong kernel revision')
    vm.run('bash','scripts/compile.sh')
    with tempfile.TemporaryDirectory(dir=root) as folder:
        work=Path(folder)
        # Reuse a local package cache only if its digest and recipe match.
        cache=vm.out/'packages.ext4'
        stamp=vm.out/'packages.sha256'
        recipe=digest(Path('fedora/packages.sh'))+' '+digest(vm.base)
        if not (stamp.is_file() and cache.is_file() and
                stamp.read_text()==recipe+' '+digest(cache)):
            vm.packages(work/'fresh.ext4')
            (work/'fresh.ext4').replace(cache)
            stamp.write_text(recipe+' '+digest(cache))
        password=secrets.token_urlsafe(21)
        (work/'admin-password').write_text(password+'\n')
        overlay=make_overlay(work,files,password,key)
        fs=work/'fedora.ext4'
        vm.copy_root(cache,fs)
        identity=uuid.uuid4()
        vm.run('tune2fs','-U',str(identity),fs)
        vm.inject(fs,overlay,'/xperia-files.tar')
        vm.stage(fs,'provision',[])
        vm.run('e2fsck','-f','-n',fs)
        ram=make_ramdisk(work,files,identity,target)
        trial=work/'check.ext4'
        vm.copy_root(fs,trial)
        vm.stage(trial,'check',['-initrd',ram],target=target)
        (work/'target').write_text(target+'\n')
        for path in (vm.kernel,vm.kernel.with_suffix('.gz'),build/'pdx215.dtb',build/'kernel.version',build/'source.commit'):
            shutil.copyfile(path,work/path.name)
        names=('target','install-key','Image','Image.gz','pdx215.dtb','kernel.version','source.commit','initramfs.cpio.gz','fedora.ext4')
        (work/'SHA256SUMS').write_text(''.join(f'{digest(work/name)}  {name}\n' for name in names))
        # Never leave a stale Android image beside a new filesystem.
        for old in ('SHA256SUMS','boot.img','boot.img.sha256'):
            (dest/old).unlink(missing_ok=True)
        for name in (*names,'admin-password','SHA256SUMS'):
            (work/name).replace(dest/name)
    print(f'Verified {target} files in out/phone. No device has been written.')
    print('Use admin for SSH and Cockpit. Keep admin-password private.')


if __name__=='__main__':
    with (root/'fedora.lock').open('w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        prepare()
