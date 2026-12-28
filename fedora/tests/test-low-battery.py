# SPDX-License-Identifier: GPL-2.0-only
"""Simulate unplugging and reconnecting without touching real power controls."""
from pathlib import Path
import runpy
import tempfile
from unittest.mock import patch

g = runpy.run_path(str(Path(__file__).resolve().parents[1]/'pdx-low-battery'))['monitor'].__globals__
with tempfile.TemporaryDirectory() as tmp:
    g['POWER'] = Path(tmp)
    def write(key, value):
        path = Path(tmp)/('qcom-battmgr-' + key)
        path.parent.mkdir(exist_ok=True)
        path.write_text(value)
    baseline = {'bat/capacity':'3', 'bat/status':'Discharging', 'bat/present':'1',
                'usb/online':'0', 'wls/online':'0'}
    for key, value in baseline.items():
        assert not g['critical']()
        write(key, value)
    assert g['critical']()
    for key, value in [('bat/capacity','4'), ('bat/capacity','-1'), ('bat/capacity',''),
                       ('bat/status','Unknown'), ('bat/status','Charging'), ('bat/present','0'),
                       ('usb/online','1'), ('wls/online','1'), ('wls/online','?')]:
        write(key, value)
        assert not g['critical'](), (key,value)
        write(key, baseline[key])
    write('bat/capacity','0')
    assert g['critical']()
    write('bat/capacity','1')
    for sequence, expected in [([True]*5+[False,False],0), ([True]*6,1),
                               ([True,False]+[True]*6,1), ([False]*10,0)]:
        with patch.dict(g, critical=iter(sequence).__next__), patch('time.sleep') as delay, \
                patch('subprocess.run') as run:
            try:
                g['monitor']()
            except StopIteration:
                pass
            assert run.call_count == expected
            if expected:
                assert run.call_args.args[0]==['/usr/bin/systemctl','--no-block','poweroff']
                assert delay.call_count>=6
print('Low battery, external power, invalid samples and reconnect OK')
