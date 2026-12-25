# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import subprocess
import tempfile
import unittest


class CardState(unittest.TestCase):
    def test_external_only(self):
        with tempfile.TemporaryDirectory() as root:
            script = Path('fedora/pdx-alsa').read_text()
            script = script.replace('/sys/class/sound/controlC$1/device/id', root + '/id')
            script = script.replace('/usr/bin/alsactl', '/usr/bin/echo')
            for name in ('XperiaPDX215', 'USB', 'Headset_1', '-bad', '', 'USB bad', '0'):
                Path(root, 'id').write_text(name + '\n')
                for index in ('0', '12', '../0'):
                    result = subprocess.run(['bash', '-c', script, 'test', index],
                                            capture_output=True, text=True)
                    if name in ('USB', 'Headset_1') and index.isdecimal():
                        self.assertEqual(result.returncode, 0)
                        self.assertIn(f'/run/pdx-alsa-{index}.pid', result.stdout)
                        self.assertTrue(result.stdout.endswith(f'rdaemon {name}\n'))
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(result.stdout, '')

    def test_udev(self):
        rule = Path('fedora/90-alsa-restore.rules').read_text()
        self.assertIn('ATTR{device/id}!="XperiaPDX215"', rule)
        self.assertIn('pdx-alsa@%n.service', rule)
        self.assertNotIn('IMPORT{program}', rule)
