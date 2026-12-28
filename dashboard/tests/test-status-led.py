# SPDX-License-Identifier: GPL-2.0-only
"""Test notifications without changing the system journal, LEDs or user state."""
from pathlib import Path
import fcntl
import json
import runpy
import tempfile
import time
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
ui = runpy.run_path(str(root/'pdx-dashboard'))['render'].__globals__
led = runpy.run_path(str(root.parent/'fedora/pdx-status-led'))['frame'].__globals__
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    ui.update(alert_file=path/'read',indicator_file=path/'indicator',alert_ready=True)
    ui['alert_file'].write_text('@1')
    led.update(STATE=ui['indicator_file'],LED=path,LOCK=path/'lock')
    for key,value in dict(max_brightness='511',multi_index='blue green red',
                          brightness='0',multi_intensity='0 0 0',trigger='[none]').items():
        (path/key).write_text(value)
    lamp = led['Lamp']()
    def event(n,priority):
        ui['add_alert'](dict(__CURSOR=f's={n}',PRIORITY=priority,MESSAGE='test',
                             __REALTIME_TIMESTAMP=n*1000000))
    event(1,6)
    assert ui['led_status']()=='ok'
    event(2,4)
    assert ui['led_status']()=='warning' and not ui['alert_errors']
    for n in range(3,123):
        event(n,n%4)
    event(122,3)
    assert ui['alert_errors']==120
    ui['publish_indicator'](time.monotonic(),(ui['led_status'](),True))
    assert led['read_state']()==('error',True)
    for state,expected in [('ok','green'),('warning','amber'),('error','red')]:
        cycle=[led['frame']((state,True),i) for i in range(20)]
        assert {k for k,v in cycle if v}=={expected,'white'}
        assert cycle[17]==('white',225)
        assert not any(led['frame']((state,False),i)[0]=='white' for i in range(20))
    assert led['TICK']==0.3
    for state,interval,phases in [('ok',50,(0,)),('warning',10,(0,)),('error',10,(0,2))]:
        for recording in (False,True):
            for step in range(150):
                color,level = led['frame']((state,recording),step)
                if recording and step%20==17:
                    assert (color,level)==('white',225)
                elif step%interval in phases:
                    assert level==(280 if state=='warning' else 511)
                else:
                    assert level==0
    lamp.show('red',511)
    assert (path/'multi_intensity').read_text().strip()=='0 0 30'
    with led['LOCK'].open() as key:
        fcntl.flock(key,fcntl.LOCK_EX)
        lamp.show('green',256)
        assert (path/'brightness').read_text().strip()=='511'
    lamp.show('green',256)
    assert (path/'brightness').read_text().strip()=='256'
    ui['publish_indicator'](time.monotonic()-60,('ok',True))
    assert led['read_state']()==('idle',False)
    for series in ui['history']:
        series.append(0)
    for orientation in (0,90,180,270):
        ui['orient'](orientation)
        ui['render']()
        ui['render'](view=3)
        assert ui['alert_errors']==120
    ui['gesture']((85,40),(85,40))
    assert ui['page']==3 and ui['led_status']()=='ok'
    assert ui['alert_file'].read_text().strip()=='s=122' and len(ui['logs'])==100
    event(123,2)
    assert not ui['acknowledge_visible_log'](False) and ui['alert_errors']==1
    event(124,4)
    assert ui['acknowledge_visible_log'](True) and ui['led_status']()=='ok'
    assert ui['alert_file'].read_text().strip()=='s=124'
    assert not ui['acknowledge_visible_log'](True)
    assert ui['current_log']()[0][0]==124
    ui['navigate'](0)
    event(125,2)
    assert not ui['acknowledge_visible_log'](True) and ui['alert_errors']==1
    ui['navigate'](3)
    assert not ui['alert_errors']
print('Alert priority, cursor, LED frames, battery lock, stale status and badge OK')
