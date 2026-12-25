# SPDX-License-Identifier: GPL-2.0-only
"""Prepare disposable ARM64 Fedora filesystems with the actual board kernel."""
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile

out = Path('out/fedora')
base = out / 'root.ext4'
board = Path(os.environ.get('KERNEL_DIR') or 'out/linux-sony-pdx215')
bundle = board/'out/bundle'
kernel = bundle/'Image'

def run(*cmd, **opts):
    return sp.run(cmd, check=True, **opts)

def inject(fs, source, dest):
    # debugfs may exit successfully despite write errors. Compare the result.
    with tempfile.TemporaryDirectory(dir=out) as d:
        copy = Path(d)/'readback'
        commands = f'write {source} {dest}\ndump {dest} {copy}\n'
        run('debugfs','-w',fs,input=commands,text=True,stdout=sp.DEVNULL)
        if copy.read_bytes() != Path(source).read_bytes():
            raise ValueError(f'Cannot stage {dest}')

def success(phase, output):
    # The serial stream can include a journald prefix and repeated CRs.
    marker = b'XPERIA_' + phase.upper().encode() + b'_OK'
    return bool(re.search(rb'(?:^|: )' + re.escape(marker) + rb'\r*$', output, re.M))

def disk_devices(target):
    if target=='ufs':
        return ['-device','ufs,id=ufs0','-device','ufs-lu,bus=ufs0,drive=root,lun=0']
    if target=='microsd':
        return ['-device','sdhci-pci','-device','sd-card,drive=root']
    if target=='usb':
        return ['-device','qemu-xhci,id=usb','-device','usb-storage,bus=usb.0,drive=root']
    raise ValueError('Unknown VM storage target')


def test_disk(fs,target):
    # Only use a private regular file in the disposable build directory.
    if fs.is_symlink() or not fs.is_file():
        raise ValueError('Expected a disposable filesystem image')
    if target=='usb':
        return fs
    if target=='microsd':
        # QEMU SD cards require a power-of-two capacity.
        with fs.open('r+b') as image:
            image.truncate(8*1024**3)
        return fs
    if target!='ufs':
        raise ValueError('Unknown VM storage target')
    disk=fs.with_name('test-ufs.raw')
    with disk.open('xb') as image:
        image.truncate(8*1024**3)
    # A dummy partition lets us test protection of userdata's siblings.
    run('sfdisk','--sector-size','4096','--no-reread','--no-tell-kernel',disk,
        input='label: gpt\nstart=256, size=256, name=other\nstart=1024, name=userdata\n',
        text=True,stdout=sp.DEVNULL)
    run('dd',f'if={fs}',f'of={disk}','bs=4M','seek=1','conv=notrunc,sparse','status=none')
    return disk


def boot(fs, phase, *, network=False, extra=(), args='', timeout=2400, target=None):
    log = out / (phase+'.log')
    qemu = os.environ.get('QEMU','qemu-system-aarch64')
    cmd = [qemu,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max',
           '-smp','4','-m','3072','-nodefaults','-display','none','-serial','stdio',
           '-monitor','none','-no-reboot','-kernel',kernel,
           '-drive',f'if=none,id=root,file={fs},format=raw',
           *(disk_devices(target) if phase in ('negative','check') else
             ['-device','virtio-blk-device,drive=root,serial=xperia-build,logical_block_size=4096,physical_block_size=4096']),
           '-device','virtio-rng-device', *extra]
    cmd += (['-netdev','user,id=net,ipv6=off','-device','virtio-net-device,netdev=net']
            if network else ['-nic','none'])
    block = '' if phase in ('negative','check') else 'root=/dev/vda rw rootfstype=ext4 '
    cmd += ['-append','console=ttyAMA0 panic=1 '+block+'systemd.firstboot=no '
            'systemd.mask=boot.mount systemd.mask=boot-efi.mount systemd.mask=initial-setup.service '
            'systemd.mask=serial-getty@ttyAMA0.service systemd.gpt_auto=0 systemd.show_status=no systemd.log_color=no '+args]
    print('Booting ARM64 VM. Log at',log,flush=True)
    with log.open('wb') as stream:
        run(*cmd,stdin=sp.DEVNULL,stdout=stream,stderr=sp.STDOUT,timeout=timeout)
    output = log.read_bytes()
    if not success(phase, output):
        raise RuntimeError(f'{phase} failed. Inspect {log}')
    if phase == 'check' and os.environ.get('XPERIA_TEST_SLEEP') == '1' and not success('sleep', output):
        raise RuntimeError(f'Missing RTC wake results. Inspect {log}')

def copy_root(src,dst):
    run('cp','--reflink=auto','--sparse=always',src,dst)

def packages(fs):
    copy_root(base,fs)
    run('truncate','-s','7G',fs)
    run('e2fsck','-f','-p',fs)
    run('resize2fs',fs)
    inject(fs,'fedora/packages.sh','/xperia-packages')
    unit=out/'packages.service'
    unit.write_text("""[Unit]
After=NetworkManager.service
Requires=NetworkManager.service
SuccessAction=poweroff
FailureAction=poweroff
[Service]
Type=oneshot
StandardOutput=journal+console
StandardError=journal+console
Environment=SYSTEMD_COLORS=0
# The Xperia kernel deliberately leaves HCTOSYS off. Use the VM PL031 for RPM.
ExecStartPre=/usr/bin/grep -q ^rtc-pl031 /sys/class/rtc/rtc0/name
ExecStartPre=/usr/bin/hwclock --hctosys --utc --noadjfile --rtc /dev/rtc0
ExecStart=/usr/bin/bash /xperia-packages
TimeoutStartSec=35min
""")
    inject(fs,unit,'/etc/systemd/system/xperia-packages.service')
    boot(fs,'packages',network=True,args='systemd.wants=xperia-packages.service enforcing=0')


def stage(fs,phase,extra,*,target=None):
    name='xperia-'+phase
    unit=out/(phase+'.service')
    deps = ('After=cockpit.socket sshd.service\nWants=cockpit.socket sshd.service'
            if phase=='check' else 'After=local-fs.target')
    unit.write_text(f"""[Unit]
{deps}
SuccessAction=poweroff
FailureAction=poweroff
[Service]
Type=oneshot
StandardOutput=journal+console
StandardError=journal+console
Environment=SYSTEMD_COLORS=0
# The Xperia kernel deliberately leaves HCTOSYS off. Use the VM PL031 for RPM.
ExecStartPre=/usr/bin/grep -q ^rtc-pl031 /sys/class/rtc/rtc0/name
ExecStartPre=/usr/bin/hwclock --hctosys --utc --noadjfile --rtc /dev/rtc0
ExecStart=/usr/bin/bash /{name}
TimeoutStartSec=10min
""")
    inject(fs,unit,'/etc/systemd/system/'+name+'.service')
    inject(fs,'fedora/'+phase+'.sh','/'+name)
    args = f'systemd.wants={name}.service'
    if phase=='provision':
        args+=' enforcing=0 systemd.mask=systemd-random-seed.service'
    if phase=='check':
        fs=test_disk(fs,target)
        args+=' systemd.setenv=XPERIA_TEST_TARGET='+target
        if os.environ.get('XPERIA_TEST_SLEEP') == '1':
            args+=' systemd.setenv=XPERIA_TEST_SLEEP=1'
    boot(fs,phase,extra=extra,args=args,timeout=780,target=target)
