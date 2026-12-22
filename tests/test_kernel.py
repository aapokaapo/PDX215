# SPDX-License-Identifier: GPL-2.0-only
"""Local integration tests with an isolated repository. No phone or remote access."""
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile
import unittest

from fedora import build


class Board(unittest.TestCase):
    def test_overlay_inputs(self):
        names = set()
        for directory, entries in build.inputs.items():
            for name in entries.split():
                self.assertTrue((Path(directory)/name).is_file(), name)
                self.assertNotIn(name, names)
                names.add(name)
        self.assertIn('pdx-dashboard', names)
        self.assertIn('pdx-touch.service', names)

    def test_pinned_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'boot').mkdir()
            (root/'scripts').mkdir()
            script = root/'scripts/fetch-kernel.sh'
            shutil.copy('scripts/fetch-kernel.sh', script)
            upstream = root/'upstream'
            sp.run(['git','init','-q',upstream], check=True)
            def commit():
                sp.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                        'commit','--allow-empty','-qm','test'], cwd=upstream, check=True)
                return sp.check_output(['git','rev-parse','HEAD'], cwd=upstream)
            pin = commit()
            newer = commit()
            (root/'boot/kernel.commit').write_bytes(pin)
            repo = root/'out/linux-sony-pdx215'
            def fetch(**kwargs):
                env = dict(os.environ, KERNEL_REPO=upstream.as_uri(), KERNEL_DIR='')
                env.update(kwargs)
                return sp.run([script], cwd=root, env=env, capture_output=True)
            result = fetch()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sp.check_output(['git','rev-parse','HEAD'],cwd=repo), pin)
            self.assertEqual(fetch(KERNEL_REPO='missing').returncode, 0)
            self.assertNotEqual(fetch(KERNEL_DIR=str(upstream)).returncode, 0)
            marker = repo/'local'
            marker.write_text('keep')
            self.assertNotEqual(fetch().returncode, 0)
            self.assertEqual(marker.read_text(), 'keep')
            marker.unlink()
            (root/'boot/kernel.commit').write_bytes(newer)
            self.assertNotEqual(fetch().returncode, 0)
            self.assertEqual(sp.check_output(['git','rev-parse','HEAD'],cwd=repo), pin)
