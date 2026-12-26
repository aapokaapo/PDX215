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

# Exercise the real key hooks against isolated sysfs and ALSA stand-ins.
with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)
    level = work/'brightness'
    (work/'actual_brightness').symlink_to(level)
    script = (root/'boot/brightness.sh').read_text()
    script = script.replace('/sys/class/backlight/pdx215',directory).replace('/run/',directory+'/')
    adjust = work/'adjust'
    adjust.write_text(script)
    adjust.chmod(0o700)
    mixer = work/'amixer'
    mixer.write_text("""#!/bin/sh
set -eu
[ "$1" != -q ] || shift
[ "$1" = -c ] && [ "$2" = XperiaPDX215 ] || exit 1
[ "$4" = 'name=Protected Speaker Playback Volume' ] || exit 1
case "$3" in
    cget) [ ! -f fail-read ] || exit 1
          echo "  ; type=INTEGER,access=rw---R--,values=1,min=0,max=$(cat maximum),step=0"
          echo "  : values=$(cat volume)" ;;
    cset) echo "$5" >volume ;;
    *) exit 1 ;;
esac
""")
    mixer.chmod(0o700)
    control = work/'pdx-speaker-volume'
    control_script = (root/'fedora/pdx-speaker-volume').read_text()
    control.write_text(control_script.replace('/run/',directory+'/').replace('/usr/bin/amixer',str(mixer)))
    control.chmod(0o700)
    hook = (root/'boot/pdx-keys.sh').read_text().replace('/bin/pdx-brightness',str(adjust))
    hook = hook.replace('/run/',directory+'/').replace('/usr/local/bin/pdx-speaker-volume',str(control))
    hook = hook.replace('/sys/bus/i2c/drivers/cs35l41/',directory+'/').replace('/dev/kmsg',directory+'/kmsg')
    def key(direction):
        subprocess.run(['sh','-c',hook,'hook','volume-'+direction,'down'],cwd=work,check=True)
    level.write_text('32')
    # Kill the actual hook with its lock held, then acquire it from a new hook.
    pause = script.replace('case "$1" in', 'echo locked; read -r line; case "$1" in')
    with subprocess.Popen(['sh','-c',pause,'adjust','up'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            assert proc.stdout.readline().strip()=='locked'
            assert subprocess.run(['flock','-n',work/'pdx-brightness.lock','true']).returncode==1
        finally:
            proc.kill()
            proc.wait(timeout=2)
    subprocess.run([adjust,'32'],timeout=2,check=True)
    for direction,target in [('up',2047),('down',32)]:
        for i in range(33):
            prev = int(level.read_text())
            key(direction)
            value = int(level.read_text())
            assert value==min(2047,prev+64) if direction=='up' else value==max(32,prev-64)
        assert value==target
    for invalid in ['2048','4095','-1','0','1x']:
        assert subprocess.run([adjust,invalid]).returncode==2 and int(level.read_text())==32
    (work/'pdx-speakers').mkdir()
    (work/'pdx-speakers/ready').touch()
    volume = work/'volume'
    maximum = work/'maximum'
    maximum.write_text('20')
    volume.write_text('20')
    for i in range(2):
        state=work/f'0-004{i}/power/runtime_status'
        state.parent.mkdir(parents=True)
        state.write_text('active')
    for direction,target in [('up',20),('down',19),('up',20)]:
        key(direction)
        assert int(volume.read_text())==target and int(level.read_text())==32
    maximum.write_text('43')
    # Reconstruct the stock Sony speaker curve independently of the helper.
    knots = [(1,-4400),(43,-2800),(73,-800),(100,0)]
    targets = [0]
    for i in range(15):
        x = 1 + 99*i//14
        for (a,y),(b,z) in zip(knots,knots[1:]):
            if a <= x <= b:
                targets.append(round(43 + (y+(z-y)*(x-a)/(b-a))/200))
                break
    assert len(set(targets)) == 16 and targets[-1] == 43
    def read_level(op='get'):
        return subprocess.check_output([control,op],cwd=work,text=True).strip()
    assert read_level()=='1 15' and read_level('raw')=='20 43'
    for i in [*range(1,16),15]:
        key('up')
        assert int(volume.read_text())==targets[i] and int(level.read_text())==32
        assert read_level()==f'{i} 15'
    for i in range(14,-1,-1):
        key('down')
        assert int(volume.read_text())==targets[i] and read_level()==f'{i} 15'
    for op,want in [('down',31),('up',34)]:
        volume.write_text('32')
        assert read_level()=='8 15' and volume.read_text()=='32'
        key(op)
        assert int(volume.read_text())==want
    volume.write_text('0')
    key('down')
    assert int(volume.read_text())==0 and int(level.read_text())==32
    # A failed audio command must never be retried as a brightness command.
    (work/'fail-read').touch()
    for _ in range(2):
        result = subprocess.run(['sh','-c',hook,'hook','volume-up','down'],cwd=work)
        assert result.returncode == 1 and int(level.read_text()) == 32 and int(volume.read_text()) == 0
        mixer.chmod(0o600)
    state.write_text('suspended')
    key('up')
    assert int(volume.read_text())==0 and int(level.read_text())==96
    mixer.chmod(0o700)
    (work/'fail-read').unlink()
    for op,want in [('get',0),('up',1),('down',0)]:
        assert subprocess.check_output([control,op],cwd=work,text=True)==f'{want} 15\n'
    assert int(level.read_text())==96
    assert subprocess.run([control,'43'],cwd=work).returncode==2
    (work/'pdx-speakers/ready').unlink()
    assert subprocess.run([control,'up'],cwd=work,stderr=subprocess.DEVNULL).returncode!=0
    assert int(volume.read_text())==0
print('Side keys, stereo volume bounds and normal brightness sweeps OK')
