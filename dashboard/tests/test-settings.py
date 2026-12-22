# SPDX-License-Identifier: GPL-2.0-only
"""Compare the dashboard and the Fedora C readers without using a real device."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
app = runpy.run_path(str(root/'dashboard/pdx-dashboard'))['render'].__globals__
for unit in ('dashboard.conf','pdx-keys.service'):
    assert 'EnvironmentFile=-/etc/pdx-idle.conf' in (root/'systemd'/unit).read_text().splitlines()

source = r'''
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "charge/policy.h"
#define PDX_LIMIT_FILE "limit"
#define PDX_SYSTEMD
#include "fedora/charge.h"
#include "boot/idle.h"
int main(int argc, char **argv) {
    long interval, lead;
    fedora_idle_defaults(argc>1 ? argv[1] : NULL, argc>2 ? argv[2] : NULL, &interval, &lead);
    printf("%u %ld %ld", fedora_charge_policy().stop, interval/1000, lead/1000);
}
'''
with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)
    executable = work/'policy'
    subprocess.run(['cc','-I',root,'-x','c','-o',executable,'-'],
                   text=True,input=source,check=True)
    file = work/'limit'
    app['limit_file'] = file
    def check(value, args=(), expected=(300,30)):
        raw = subprocess.check_output([executable,*args],text=True,cwd=work,timeout=2)
        assert tuple(map(int,raw.split())) == (value,*expected), (args,raw)
        assert app['load_charge_limit']() == value
        env = dict(zip(('PDX_IDLE_SECONDS','PDX_DIM_SECONDS'),args))
        assert app['system_idle_defaults'](env) == (*expected,20), args

    check(80)
    for value in range(50,101,5):
        for suffix in ('','\n'):
            file.write_bytes((str(value)+suffix).encode())
            check(value)
    for invalid in (b' 85\n',b'85\r\n',b'95\n\n',b'85 ',b'55\0',b'90\xff',b'10000',b'9'*4096):
        file.write_bytes(invalid)
        check(80)
    file.unlink()
    (work/'other').write_text('95\n')
    file.symlink_to('other')
    check(80)
    file.unlink()
    os.mkfifo(file)
    check(80)
    file.unlink()
    for args,expected in [
        (('300',),(300,30)), (('5','3'),(300,3)), (('0','30'),(0,0)),
        (('10','25'),(10,5)), (('11','7'),(11,5)), (('90','0'),(90,0)),
        (('86400','86400'),(86400,43200)), (('86401','90000'),(300,30)),
        (('',''),(300,30)), (('010','02'),(10,2)), (('000010','invalid'),(300,30)),
    ]:
        check(80,args,expected)
print('Fedora and dashboard agree on timeouts, charge limits and invalid input')
