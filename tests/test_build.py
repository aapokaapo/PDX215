# SPDX-License-Identifier: GPL-2.0-only
"""Offline regression checks. Never open a phone, partition or real boot image."""
import gzip
import lzma
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from boot import package
from fedora import build


class BuildTests(unittest.TestCase):
    def test_recovery_and_memory(self):
        args = package.CMD.split()
        self.assertEqual([a for a in args if a.startswith('panic=')], ['panic=10'])
        self.assertNotIn('systemd.zram=0', args)
        directory = 'mkosi.extra/etc/systemd/system.conf.d'
        name = 'pdx-watchdog.conf'
        self.assertIn(name, build.inputs[directory].split())
        self.assertIn('[Manager]\nRuntimeWatchdogSec=20s\n', (Path(directory)/name).read_text())
        self.assertIn("'RuntimeWatchdogSec=20s'", Path('fedora/check.sh').read_text())
        for pkg in ['zram-generator-defaults', 'systemd-oomd-defaults', 'cryptsetup']:
            for file in ['fedora/packages.sh', 'mkosi.conf.d/packages.conf']:
                self.assertIn(pkg, Path(file).read_text().split())

    def test_wired_audio(self):
        for pkg in ['alsa-utils', 'alsa-ucm', 'alsa-ucm-utils']:
            for file in ['fedora/packages.sh', 'mkosi.conf.d/packages.conf']:
                self.assertIn(pkg, Path(file).read_text().split())
        directory = Path('fedora/ucm2')
        profile = 'Xperia-PDX215.conf'
        hifi = 'Xperia-PDX215-HiFi.conf'
        for name in (profile, hifi):
            self.assertIn(name, build.inputs[str(directory)].split())
            self.assertIn(name, Path('fedora/provision.sh').read_text().split())
        self.assertIn(f'File "{hifi}"', (directory/profile).read_text())
        config, guard, speaker = (directory/hifi).read_text().partition('If.ProtectedSpeakers {')
        self.assertTrue(guard)
        self.assertIn("Control \"name='L Protected Speaker Switch'\"", speaker)
        self.assertIn('Path "/run/pdx-speakers/ready"', speaker)
        self.assertIn('True.SectionDevice."Speaker"', speaker)
        self.assertIn('ConflictingDevice [ "Headphones" ]', speaker)
        enable, disable = speaker.split('DisableSequence [')
        route = "name='SEN_MI2S_RX Audio Mixer MultiMedia1'"
        self.assertIn(f"{route} 1", enable)
        self.assertIn(f"{route} 0", disable)
        for side in 'LR':
            for setting in ('Digital PCM Volume', 'Analog PCM Volume'):
                self.assertIn(f"name='{side} {setting}' 0", enable)
            for rx in (1, 2):
                self.assertIn(f"name='{side} DSP RX{rx} Source' ASPRX1", enable)
            self.assertIn(f"name='{side} PCM Source' DSP", enable)
            switch = f"name='{side} Protected Speaker Switch'"
            self.assertLess(enable.index(switch+' 1'), enable.index(route))
            self.assertLess(disable.index(route), disable.index(switch+' 0'))
            self.assertIn(f"name='{side} PCM Source' ASP", disable)
        devices = {line.split('"')[1] for line in config.splitlines()
                   if line.startswith('SectionDevice.')}
        self.assertEqual(devices, {'Mic', 'Headset', 'Headphones'})
        self.assertIn('CaptureFrontend "MultiMedia2"', config)
        self.assertIn('PlaybackPCM "hw:${CardId},0"', config)
        # A wired route must never program the two CS35L41 codecs or
        # connect the senary speaker backend, even during teardown.
        for text in ((directory/profile).read_text(), config):
            for line in text.splitlines():
                line = line.strip()
                if line.startswith('cset'):
                    self.assertRegex(line, r"""^cset\s+"name='(?:HPH[LR] Volume'|RX_CODEC_DMA_RX_0 """
                                     r"""Audio Mixer MultiMedia1'|TX[ _]|\$\{var:CaptureFrontend\} Mixer TX_CODEC_DMA_)""")
                if line.startswith('Include.'):
                    self.assertRegex(line, r'\.File "/codecs/(?:qcom-lpass/rx-macro|wcd938x)/Headphone')

    def test_early_firmware(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            def dump(tool, flag, command, image):
                self.assertEqual(image, root/'fedora.ext4')
                target = Path(command.split()[-1])
                target.write_bytes(lzma.compress(b'test') if target.suffix == '.xz' else b'db')
            with patch.object(build.vm, 'run', side_effect=dump):
                build.early_firmware(root/'fedora.ext4', root/'fw')
            self.assertEqual(sorted(p.name for p in (root/'fw/qca').iterdir()),
                             ['wcnhpbtfw10.tlv.xz', 'wcnhpnv10.bin.xz'])
            with patch.object(build.vm, 'run'), self.assertRaises(ValueError):
                build.early_firmware(root/'fedora.ext4', root/'missing')

    def test_layout(self):
        raw=b'ARM64 test'*40
        compressed=gzip.compress(raw)
        dtb=struct.pack('>II',0xd00dfeed,8)
        self.assertEqual(package.validate_layout(raw,compressed,dtb,b'ram'),3*4096)
        for args in ((b'other',compressed,dtb,b'x'),(raw,compressed,dtb+b'x',b'x')):
            with self.assertRaises(ValueError):
                package.validate_layout(*args)
        with patch.object(package,'CAPACITY',4096),self.assertRaises(ValueError):
            package.validate_layout(raw,compressed,dtb,b'x')
        with patch.object(package,'OFFSET',0x8001),self.assertRaises(ValueError):
            package.validate_layout(raw,compressed,dtb,b'x')

    def test_recovery_required(self):
        with patch.dict('os.environ',RECOVERY_BOOT='/nonexistent/stock/boot.img'),self.assertRaises(ValueError):
            package.recovery()

    def test_only_reviewed_firmware(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            source=root/'firmware'
            source.write_bytes(b'checked')
            (root/'private').write_bytes(b'other')
            with patch.object(build,'firmware',return_value=[('firmware',build.digest(source))]):
                self.assertEqual(build.verify_firmware(root),{'firmware':source})
                source.write_bytes(b'wrong')
                with self.assertRaises(ValueError):
                    build.verify_firmware(root)
                source.unlink()
                with self.assertRaises(ValueError):
                    build.verify_firmware(root)

    def test_guest_output(self):
        from fedora.vm import success
        for line in (b'XPERIA_CHECK_OK\r\n',b'[  123.0000] bash[311]: XPERIA_CHECK_OK\r\r\n'):
            self.assertTrue(success('check', line))
            self.assertFalse(success('provision', line))
        self.assertFalse(success('check', b'XPERIA_CHECK_OK incomplete'))
        self.assertFalse(success('check', b'NO_XPERIA_CHECK_OK'))

    def test_block_rescan(self):
        import subprocess
        init = Path("boot/init.c").read_text()
        body = init[init.index("enum { RESCAN"):init.index("static void stop(")]
        stub = r"""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <assert.h>
#include <string.h>
#include <stdio.h>
struct root_device { char name[64], parent[64], path[72]; };
struct linux_dirent64 { unsigned d_reclen; char d_name[16]; };
enum medium { USB, UFS };
static int scans, listed, missing, failure, guards, error;
static int open_dir(void) { listed=0; return ++scans; }
#define open(path,flags) open_dir()
#define close(fd) ((void)(fd))
#define transport(a,b) USB
#define usb_path(link) 0
#define userdata(a,b) 0
#define matches(dev,id) 1
#define protect(dev) (guards++,failure)
static int getdents64(int dir,struct linux_dirent64 *d,int n)
{
    if (listed++) return 0;
    *d=(struct linux_dirent64){sizeof(*d),"sdb1"};
    return sizeof(*d);
}
static int readlink(const char *name,char *link,int n)
{
    if (scans<=missing) { errno=error; return -1; }
    return snprintf(link,n,"/devices/usb1/block/sdb/sdb1");
}
"""
        exercise = r"""
int main(void)
{
    struct root_device root={0};
    unsigned char id[16]={0};
    missing=1; error=ENOENT;
    assert(scan(&root,USB,id,0)==1 && scans==2 && !strcmp(root.path,"/dev/sdb1"));
    scans=0; missing=50; error=ENODEV;
    assert(scan(&root,USB,id,0)==0 && scans==4);
    scans=0; error=EACCES;
    assert(scan(&root,USB,id,0)==-1 && scans==1);
    root=(struct root_device){0};
    scans=0; error=ENOENT;
    assert(scan(&root,USB,id,1)==-1 && !guards);
    scans=0; missing=1; failure=1;
    assert(scan(&root,USB,NULL,1)==-1 && guards==1 && scans==2);
    scans=0; failure=0;
    assert(scan(&root,USB,id,1)==0 && guards==2 && scans==2);
}
"""
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d)/"scan"
            subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", binary],
                           input=stub+body+exercise, text=True, check=True)
            subprocess.run([binary], check=True)

    def test_storage_selection(self):
        with patch.dict('os.environ',clear=True):
            self.assertEqual(build.selected_target(),'ufs')
            self.assertIsNone(build.public_key())
        for target in ('ufs','microsd','usb'):
            with patch.dict('os.environ',TARGET=target.upper()):
                self.assertEqual(build.selected_target(),target)
        for target in ('','auto','/dev/sda','sd','usb '):
            with patch.dict('os.environ',TARGET=target),self.assertRaises(ValueError):
                build.selected_target()

    def test_admin_key(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            private=Path(d)/'guest'
            public=private.with_suffix('.pub')
            subprocess.run(['ssh-keygen','-q','-t','ed25519','-C','test','-N','','-f',private],
                           check=True)
            with patch.dict('os.environ',SSH_PUBLIC_KEY=str(private)),self.assertRaises(ValueError):
                build.public_key()
            with patch.dict('os.environ',SSH_PUBLIC_KEY=str(public)):
                data=public.read_bytes()
                self.assertEqual(build.public_key(),data)
                public.write_bytes(data+data)
                with self.assertRaises(ValueError):
                    build.public_key()
