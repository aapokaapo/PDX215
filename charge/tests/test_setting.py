# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the same parser as the privileged Fedora thermal worker."""
from pathlib import Path
import subprocess as sp
import tempfile
import unittest


class Limit(unittest.TestCase):
    def test_limit_file(self):
        src = r'''
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
#include <stdio.h>
#include <sys/stat.h>
#include "charge/policy.h"
#define PDX_LIMIT_FILE "limit"
#include "fedora/charge.h"
int main(void) {
    struct charge_policy cfg = fedora_charge_policy();
    unsigned long long hold = 0;
    if (charge_pause(&cfg, 0, &hold, cfg.stop) != 1 ||
        charge_pause(&cfg, 1, &hold, cfg.stop - 1) != 1 ||
        charge_pause(&cfg, 2, &hold, cfg.resume) != 0 || hold)
        return 1;
    printf("%u %u", cfg.stop, cfg.resume);
}
'''
        root=Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as d:
            sp.run(['cc','-I',root,'-x','c','-','-o','read'],cwd=d,input=src,text=True,check=True)
            file=Path(d)/'limit'
            def check(value):
                actual=sp.check_output(['./read'],cwd=d,text=True,timeout=2)
                self.assertEqual(actual,f'{value} {value-5}')
            check(80)
            for value in range(50,101,5):
                file.write_text(str(value)+'\n')
                check(value)
            for bad in (b'',b'001',b'45',b'72',b'101',b'100x',b'55\0',b'90\n5',b'0'*4096):
                file.write_bytes(bad)
                check(80)
            file.unlink()
            file.symlink_to('read')
            check(80)
            file.unlink()
            import os
            os.mkfifo(file)
            check(80)
