# SPDX-License-Identifier: GPL-2.0-only
"""Run the first-boot helper on a temporary filesystem with simulated package tools."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class VPNTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        self.request = root/'etc/pdx-vpn-install'
        self.calls = root/'calls'
        self.repos = root/'etc/yum.repos.d'
        self.repos.mkdir(parents=True)
        (root/'etc/pki/rpm-gpg').mkdir(parents=True)
        source = Path('fedora/pdx-install-vpn').read_text()
        self.script = root/'install'
        self.script.write_text(source.replace('/etc/', str(root)+'/etc/'))
        for command in ('curl','dnf','rpm','sha256sum','restorecon','nm-online'):
            stub = root/command
            stub.write_text("""#!/bin/bash
name=${0##*/}
echo "$name $*" >>"$CALLS"
if [[ $name == curl ]]; then
    while [[ $1 != -o ]]; do shift; done
    echo test >"$2"
fi
[[ $name != "$FAIL" ]]
""")
            stub.chmod(0o755)

    def invoke(self, fail='', success=True):
        env = dict(PATH=f'{self.root}:/usr/bin', FAIL=fail, CALLS=str(self.calls), TMPDIR=str(self.root))
        result = subprocess.run(['bash', self.script], env=env, capture_output=True, timeout=5)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def test_combinations(self):
        choices = [('zerotier','zerotier-one'), ('wireguard','wireguard-tools'), ('tailscale','tailscale')]
        for mask in range(8):
            with self.subTest(mask=mask):
                selected = [pair for i,pair in enumerate(choices) if mask & (1<<i)]
                if selected:
                    self.request.write_text(''.join(f'{name}\n' for name,_ in selected))
                calls = self.invoke()
                if not selected:
                    self.assertFalse(calls)
                    continue
                installs = [c.split(' install ')[1] for c in calls if c.startswith('dnf ')]
                self.assertEqual(installs,[' '.join(package for _,package in selected)])
                self.assertFalse(self.request.exists())
                self.assertEqual(sum(c.startswith('curl ') for c in calls),
                                 sum(name!='wireguard' for name,_ in selected))
                for name,pkg in selected:
                    if name!='wireguard':
                        repo = self.repos/f'xperia-{name}.repo'
                        self.assertIn(f'includepkgs={pkg}\ngpgcheck=1',repo.read_text())
                self.calls.unlink()
                self.assertFalse(self.invoke())

    def test_failure_retains_request(self):
        self.request.write_text('tailscale\n')
        for failure in ('nm-online','curl','sha256sum','dnf','rpm'):
            self.calls.unlink(missing_ok=True)
            calls = self.invoke(failure, success=False)
            self.assertTrue(self.request.exists())
            if failure in ('nm-online','curl','sha256sum'):
                self.assertFalse(any(c.startswith('dnf ') for c in calls))
        self.invoke()
        self.assertFalse(self.request.exists())

    def test_invalid_is_rejected_before_download(self):
        for invalid in ('','unknown','--repo','wireguard\nwireguard','zerotier\n!'):
            self.request.write_text(invalid)
            self.assertFalse(self.invoke(success=False))
