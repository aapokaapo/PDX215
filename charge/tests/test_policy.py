# SPDX-License-Identifier: GPL-2.0-only
"""Exercise userspace hysteresis and the current driver pause deadline together."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest


class ChargePolicy(unittest.TestCase):
    def test_decisions(self):
        root = Path(__file__).resolve().parents[2]
        kernel = Path(os.environ.get('KERNEL_DIR') or root/'out/linux-sony-pdx215')
        patch = (kernel/'patches/power/fcc.patch').read_text()
        code = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+'))
        start = code.index('static int pdx_care_target(')
        end = code.index('\n}', start) + 2
        test = r'''
#include <assert.h>
#include <stdbool.h>
#include "policy.h"
typedef unsigned long long u64;
#define min(a,b) ((a)<(b)?(a):(b))
''' + code[start:end] + r'''
int main(void)
{
    const struct charge_policy *cfg = &default_charge_policy;
    const struct charge_policy invalid = {75, 80, 1800};
    const struct charge_policy custom = {90, 85, 60};
    const u64 starts[] = {0, 999, 1000, 1001, 2000};
    for (unsigned i = 0; i < sizeof(starts)/sizeof(starts[0]); ++i) {
        for (int soc = 0; soc <= 100; ++soc) {
            u64 next = starts[i];
            int pause = charge_pause(cfg, 1000, &next, soc);
            int expected = soc >= 80 || (soc > 75 && starts[i] > 1000);
            assert(pause == expected);
            assert(next == (soc >= 80 ? 2800 : expected ? starts[i] : 0));
            int target = pdx_care_target(1000, next, soc, 4450, 3050, true, true);
            assert(target == (expected ? 0 : 3050));
        }
    }
    u64 deadline = 0;
    assert(charge_pause(&invalid, 1, &deadline, 90) == -1 && !deadline);
    assert(charge_pause(&custom, 1, &deadline, 90) == 1 && deadline == 61);
    assert(charge_pause(&custom, 2, &deadline, -1) == -1 && deadline == 61);
    assert(charge_pause(&custom, 3, &deadline, 101) == -1 && deadline == 61);
    assert(charge_pause(&custom, 60, &deadline, 86) == 1 && deadline == 61);
    assert(charge_pause(&custom, 61, &deadline, 86) == 0 && !deadline);
    assert(charge_pause(&custom, 62, &deadline, 90) == 1);
    assert(charge_pause(&custom, 63, &deadline, 85) == 0 && !deadline);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'policy'
            subprocess.run(['cc', '-Wall', '-Werror', '-I', root/'charge',
                            '-x', 'c', '-', '-o', exe], input=test, text=True, check=True)
            subprocess.run([exe], check=True)
