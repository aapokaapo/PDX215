# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the manual guards with a fake fastboot, never a device."""
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile
import unittest


class FlashChecks(unittest.TestCase):
    def test_check_only_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('scripts','boot','out/phone'):
                (root/name).mkdir(parents=True)
            script = root/'scripts/flash.sh'
            shutil.copy('scripts/flash.sh', script)
            pin = Path('boot/kernel.commit').read_bytes()
            (root/'boot/kernel.commit').write_bytes(pin)
            phone = root/'out/phone'
            (phone/'source.commit').write_bytes(pin)
            (phone/'target').write_text('ufs\n')
            (phone/'boot.img').write_bytes(b'ANDROID!'+bytes(4096))
            for manifest, files in [('SHA256SUMS',['target','source.commit']),('boot.img.sha256',['boot.img'])]:
                (phone/manifest).write_bytes(sp.check_output(['sha256sum',*files],cwd=phone))
            fake = root/'fastboot'
            fake.write_text('''#!/bin/bash
if [[ $1 == devices ]]; then echo "TEST fastboot"; exit; fi
if [[ "$1 $2 $3" != "-s TEST getvar" ]]; then touch unexpected; exit 1; fi
case "$4" in
product) result=XQ-BC52 ;;
current-slot) result=a ;;
slot-retry-count:a) result=4 ;;
slot-unbootable:*) result=no ;;
partition-size:boot_a) result=0x6000000 ;;
unlocked|slot-successful:b) result=yes ;;
*) exit 1 ;;
esac
if [[ $4 == "$bad" ]]; then result=invalid; fi
echo "$4: $result" >&2
''')
            fake.chmod(0o755)
            def run(bad='', serial='TEST'):
                return sp.run([script,serial],cwd=root, capture_output=True,
                              env=dict(os.environ,PATH=str(root)+':'+os.environ['PATH'],bad=bad))
            result = run()
            self.assertEqual(result.returncode,0,result.stderr)
            for field in ('product','unlocked','current-slot','slot-retry-count:a',
                          'slot-unbootable:a','slot-successful:b','slot-unbootable:b',
                          'partition-size:boot_a'):
                self.assertNotEqual(run(field).returncode,0,field)
            self.assertNotEqual(run(serial='OTHER').returncode,0)
            (phone/'boot.img').write_bytes(b'ANDROID!'+bytes(5000))
            self.assertNotEqual(run().returncode,0)
            self.assertFalse((root/'unexpected').exists())
