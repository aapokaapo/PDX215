# SPDX-License-Identifier: GPL-2.0-only
import runpy
import tempfile
from pathlib import Path
from unittest.mock import patch

dashboard = Path(__file__).resolve().parents[1]
g = runpy.run_path(str(dashboard/'pdx-dashboard'))['render'].__globals__
h = runpy.run_path(str(dashboard.parent/'fedora/pdx-airplane'))['apply'].__globals__
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    saved, fault = root/'restore.json', root/'incomplete'
    g.update(page=5, airplane_dir=root)
    policy = dict(wifi=True,wwan=False)
    def nm(*args):
        if args[0]=='radio':
            policy[args[1]] = args[2]=='on'
        elif args[0]=='-g' and args[1]=='WIFI,WWAN':
            return ':'.join('enabled' if v else 'disabled' for v in policy.values())
        else:
            return ''
    h.update(base=root, saved=saved, fault=fault, rf=root, nm=nm, modem_off=lambda:True)
    for i,kind in enumerate(('wlan','bluetooth','nfc')):
        p = root/f'rfkill{i}'
        p.mkdir()
        (p/'type').write_text(kind)
        (p/'name').write_text('hci0' if i==1 else kind)
        (p/'soft').write_text(str(int(i==1)))
    def values():
        return [int(p.read_text()) for _,p in sorted(h['switches']().items())]
    h['apply']('on')
    assert g['airplane_on']() and not any(policy.values()) and values()==[1,1,1]
    (p/'soft').write_text('0')
    h['apply']('on')
    assert values()==[1,1,1]
    h['modem_off'] = lambda:False
    try:
        h['apply']('check')
        raise AssertionError('unconfirmed modem')
    except RuntimeError:
        assert g['airplane_warning']()
    g.update(devices={'wlan':('wifi','disconnected'),'eth0':('ethernet','connected')})
    assert g['action']('wlan') is None and g['action']('eth0')=='disconnect'
    for angle in (0,90,180,270):
        g['orient'](angle)
        g['render']()
        g['offset'] = min(g['settings_limit'](),g['settings_cards']()['airplane'][1]-g['top'])
        x,y,w,height = g['settings_cards'](g['offset'])['airplane']
        with patch('subprocess.Popen') as start:
            g['settings_tap'](x+w/2,y+height/2)
            assert start.call_args.args[0][-1]=='off'
            start.return_value.returncode=0
            assert g['finish_airplane']()
    h['apply']('off')
    h['apply']('off')
    assert not g['airplane_on']() and not g['airplane_warning']()
    assert values()==[1,0,0] and policy==dict(wifi=True,wwan=False)
    with patch('subprocess.Popen') as start, patch.dict(g, wifi_link='active'):
        g['toggle_airplane']()
        assert start.call_args.args[0][-1]=='on'
        start.return_value.returncode=0
        with patch.dict(g, share=lambda op,background: calls.append((op,background))):
            calls=[]
            assert g['finish_airplane']() and calls==[('show',True)]
print('Airplane mode OK')
