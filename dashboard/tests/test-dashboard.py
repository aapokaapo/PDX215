# SPDX-License-Identifier: GPL-2.0-only
"""Run on Fedora with the same Python packages as the dashboard."""
import runpy
from pathlib import Path

app = runpy.run_path(str(Path(__file__).resolve().parents[1].joinpath('pdx-dashboard')))
g = app['gesture'].__globals__
delta = g['activity_delta']
old = (0,100,10,200)
assert delta(old,(10**9,9600100,260,950))==(50,25)
assert delta(old,(10**9,19200100,10,1200))==(0,0)
assert delta(old,(10**9,100,1010,200))==(100,100)
for new in [(10**9,None,None,None),(10**9,10,1,1),(10**9,32000100,10,200),
            (0,100,10,200),(6*10**9,110,15,212)]:
    assert delta(old,new)==(None,None)
assert g['uptime_text'](59)=='00:00'
assert g['uptime_text'](90060)=='1d 01:01'
finger = app['Finger'](1643, 3839)


def swipe(a, b):
    for event in [(3,57,1),(3,53,800),(3,54,a),(0,0,0),
                  (3,54,b),(0,0,0),(3,57,-1),(0,0,0)]:
        finger.feed(*event)


swipe(3000,300)
assert g['page'] == 1
swipe(3000,300)
assert g['page'] == 2
swipe(300,3000)
assert g['page'] == 1
def choose_tab(target):
    x,y,w,h = g['tab_button']()
    point = (x+w/2,y+h/2)
    g['gesture'](point,point)
    assert g['modal']==('tabs',)
    g['render']()
    for i,x,y,w,h in g['tab_choices']():
        assert 0<=x<x+w<=g['W'] and 0<=y<y+h<=g['H']
        if i==target:
            point = (x+w/2,y+h/2)
    g['gesture'](point,point)
    assert g['modal'] is None and g['page']==target


choose_tab(0)
# Dismiss outside the menu over the CPU card, without opening its popup.
for point in [(500,40),(120,210)]:
    g['gesture'](point,point)
assert g['modal'] is None
assert g['page'] == 0
import sys
from unittest.mock import patch
if '--live' in sys.argv:
    g['sample']()
    g['worker'].join()
else:
    with patch.object(g['psutil'],'net_if_stats',return_value={}), \
         patch.object(g['psutil'],'net_if_addrs',return_value={}), \
         patch.dict(g,radio=lambda: None), \
         patch.object(g['subprocess'],'check_output',return_value=b'[]') as query:
        g['sample']()
        g['worker'].join()
        assert query.call_count==2
initial_angle = g['angle']
assert not g['pod_error']
for rotation in (0,90,180,270):
    g['orient'](rotation)
    for code in g['languages']:
        g['language'] = code
        for index in range(len(g['tabs'])):
            view = g['render'](view=index)
            assert (view.get_width(),view.get_height()) == (g['W'],g['H'])
g['language'] = 'en'
g['orient'](initial_angle)
print('Swipe, tap, all tabs, languages, orientations and Podman OK')
g.update(page=0,modal=None,transition=None)
tap = lambda x,y: g['gesture']((x,y),(x,y))
for i,name in enumerate(('cpu','ram','disk')):
    tap(*[(140,165),(140,306),(954,240)][i])
    assert g['modal']==(name,)
    g['render']()
    tap(1060,85)
assert not g['modal']
g['net']={'wlan0':(True,['10.1.1.1','fd00::1'],1.2,2.1),'usb0':(True,[],0,0)}
g['devices']={'wlan0':('wifi','connected'),'usb0':('ethernet','unmanaged')}
choose_tab(1)
assert len(g['rows']())==2 and not g['action']('usb0')
tap(1100,205)
assert g['modal']==('network','wlan0','disconnect')
tap(540,390)
assert not g['pending']
calls=[]
g['change_link']=lambda *args:calls.append(args)
tap(1100,205)
tap(900,385)
assert calls==[('wlan0','disconnect')]
g['devices']['wlan0']=('wifi','disconnected')
assert g['action']('wlan0')=='connect'
assert list(g['connections']())==['usb0']
assert [x[1] for x in g['overview_links']()]==['usb0']
x,y,w,h=g['connect_button']()
tap(x+1,y+1)
assert g['connect_menu'] and g['rows']()==[('wlan0',False,[],0,0)]
g['render']()
tap(x+1,y+1)
assert not g['connect_menu']
old=g['render']()
choose_tab(3)
assert g['page']==3
g['logs']=[(123,'Test','Rivi',6)]*20
new=g['render']()
anim=g['Animation'](old,new,g['transition'])
assert anim.step(anim.start) is not new and anim.step(anim.start+.16) is new
g['gesture']((400,405),(400,195))
assert g['offset']>0
anim=g['Animation'](old,g['render'](),g['transition'])
assert anim.step(anim.start+.05).get_width()==1280
tap(450,215)
assert g['modal'][0]=='log'
g['render']()
print('Details, grouped addresses, network confirmation, log and animations OK')
levels = [g['signal_level'](v) for v in ('0','1','25','26','50','51','75','76','100','–',None)]
assert levels == [0,1,1,2,2,3,3,4,4,None,None]
g.update(modal=None,offset=0,wireless={'wlan0':('Test','51'),'wwan0':('Mobiili','75')})
for page in (0,1):
    g['page']=page
    g['render']()
print('Signal levels and both views OK')
care = 'online=1 soc=79 pause=1 fresh=1 limit_uA=0 verified=1'
mode = g['charge_mode']
assert mode('Discharging','1',care)=='paused'
assert mode('Discharging','0',care)=='discharging'
assert mode('Charging','1',care.replace('pause=1','pause=0'))=='charging'
assert mode('Not charging','1',care.replace('verified=1','verified=0'))=='idle'
assert mode('Full','1','')=='idle'
for state in ('charging','paused','discharging','idle'):
    g.update(battery_mode=state,modal=None,page=0)
    g['render']()
print('Battery states OK')
g.update(page=3,offset=0,modal=None,logs=[(0,'Test','Scroll',6)]*40)
drag=g['Drag']()
drag.feed(0,1,400,1700)
assert drag.feed(20000000,2,550,1700) and g['offset']==50
drag.feed(40000000,3,700,1700)
assert g['offset']==100 and drag.coast(.016) and g['offset']>100
drag.feed(70000000,1,700,1700)
assert not drag.coast(.016)
print('Live scroll and inertia OK')
g.update(page=0,net={name:(True,[],0,0) for name in ('usb0','eth0','wlan0','rmnet_ipa0','tun0')},devices={
    'lo':('loopback','connected'), 'usb0':('ethernet','unmanaged'),
    'eth0':('ethernet','connected'), 'wlan0':('wifi','connected'),
    'rmnet_ipa0':('wwan','unmanaged'), 'tun0':('tun','connected')},
    wireless={'wlan0':('Test','51'),'rmnet_ipa0':('Mobiili','75')})
links = g['overview_links']()
assert [l[0] for l in links] == ['ethernet','net','cell','usb','vpn']
assert [l[3] for l in links[1:3]] == ['51','75']
g['render']()
g['wireless'].clear()
assert g['overview_links']()[2][3] is None
g['render']()
for dev,kind,mark in [('ztabc','ethernet','mesh'),('wg0','wireguard','vpn'),
                      ('podman0','bridge','bridge'),('qmapmux0','','cell'),
                      ('wlp1s0','','net'),('unknown','','link')]:
    assert g['network_icon'](dev,kind)==mark
print('Shared network type icons OK')
calls=[]
g['share']=calls.append
tap(156,451)
assert g['page']==0 and not g['modal'] and not calls
tap(1169,455)
assert calls==['show']
for ap in (False,True):
    g['modal']=('wifi',dict(ap=ap,name='Test',matrix=[[False]*33 for i in range(33)]))
    g['render']()
    tap(830,380)
    if not ap:
        assert g['modal']==('wifi-confirm',) and calls==['show']
        g['render']()
        tap(850,395)
assert calls==['show','start','stop']
print('Wi-Fi QR and AP controls OK')

from tempfile import TemporaryDirectory
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    def put(path,value):
        f = root/path
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_text(str(value))

    for i,(name,t) in enumerate([('cpu1-thermal',37500),('cpu7-top-thermal',41000),
                                 ('qcom-battmgr-usb',-40000),('mem-thermal','invalid')]):
        put(f'class/thermal/thermal_zone{i}/type',name)
        put(f'class/thermal/thermal_zone{i}/temp',t)
    put('class/power_supply/qcom-battmgr-bat/voltage_now',4000000)
    put('class/power_supply/qcom-battmgr-bat/current_now',-250000)
    put('class/hwmon/hwmon54/name','ath11k_hwmon')
    put('class/hwmon/hwmon54/temp1_input',32000)
    values=g['sensor_readings'](root)
    assert values['Suoritin'][0]==41 and values['Wi-Fi'][0]==32
    assert values['Akun teho'][0]==-1 and values['USB-tulo'][0] is None
    wls = 'class/power_supply/qcom-battmgr-wls/'
    assert 'Qi-tulo' not in values
    put(wls+'online',1)
    put(wls+'voltage_now',5000000)
    assert g['sensor_readings'](root)['Qi-tulo'][0] is None
    put(wls+'current_now',750000)
    assert 'Qi-tulo' not in g['sensor_readings'](root,groups={'temperature'})
    g['update_sensors'](g['sensor_readings'](root,groups={'power'}))
    assert g['sensor_values']['Qi-tulo'][:2]==(3.75,'W')
    assert ('Akun teho','Qi-tulo') in g['view_rows'](4)
    g['update_sensors']({'USB-tulo':(1.0,'W','')})
    assert ('USB-tulo',) in g['view_rows'](4)
    put(wls+'online',0)
    g['update_sensors'](g['sensor_readings'](root,groups={'power'}))
    assert 'Qi-tulo' not in g['sensor_values'] and 'Qi-tulo' not in g['sensor_series']
    assert values['USB-lämpötila'][0] is None and values['Muisti'][0] is None
g.update(page=0,modal=None,offset=0)
choose_tab(4)
assert g['page']==4
g['render']()
for i in range(35):
    g['update_sensors'](values)
assert len(g['sensor_series']['Akun teho'])==30
g['render']()
g['gesture']((400,420),(400,140))
assert g['offset']>0
g['render'](g['limit']())
g['gesture']((600,250),(150,250))
assert g['page']==5
g['render']()
g['gesture']((600,250),(150,250))
assert g['page']==0
print('Sensor scaling, unavailable readings, charts and navigation OK')
parse=g['ssc_value']
assert parse('accelerometer','Accelerometer sensor measurement: X=3 Y=4 Z=0 m/s²')[0]==5
assert parse('light','Light sensor measurement: 0.000 Lux')[0]==0
assert parse('compass','Compass sensor measurement: nan °') is None
assert parse('gyroscope','Gyroscope sensor measurement: X=1 Y=2') is None
assert parse('proximity','Proximity sensor measurement: NEAR')[0]==1
assert parse('proximity','Proximity sensor measurement: FAR')[0]==0
assert parse('light','Unable to open light sensor') is None
print('SSC data parsing OK')
g.update(page=4,modal=None,offset=0)
assert g['rows']()==[('Akun teho','USB-tulo'),('Lämpötilat',),g['vectors'],g['indicators']]
assert sum(map(g['height'],g['rows']()[:2]))==g['bottom']-g['top']
for i in range(35):
    for kind in ('accelerometer','gyroscope','magnetometer'):
        name,unit=g['ssc_types'][kind]
        magnitude,xyz=parse(kind,f'{kind} sensor measurement: X={-i} Y=4 Z=0')
        g['update_sensors']({name:(magnitude,unit,xyz)})
        assert g['sensor_series'][name,'X'][-1]==-i
        assert g['sensor_series'][name,'Y'][-1]==4
        assert g['sensor_series'][name,'Z'][-1]==0
for heading in (0,90,180,270,359):
    g['update_sensors']({'Kompassi':(heading,'°',''),'Lähitunnistin':(heading%2,'near','')})
    g['render']()
assert len(g['sensor_series']['Kiihtyvyys','X'])==30
g.update(sensor_due=101,motion_due=100)
assert g['poll_sensors'](100)
assert not g['poll_sensors'](100.05)
assert g['poll_sensors'](100.11)
g['render']()
print('Grouped temperatures, nine axis histories, compass, proximity and 100 ms cadence OK')

g.update(page=1,modal=('sim','pin3'),transition=None)
assert g['render']().get_width()==1280
for _ in range(10):
    tap(615,135)
assert bytes(g['pin_digits'])==b'1'*8
tap(616,420)
assert len(g['pin_digits'])==7
tap(1060,82)
assert not g['pin_digits'] and not g['modal']
g['modal']=('sim','pin1')
tap(615,135)
assert not g['pin_digits']
g['modal']=None
print('SIM1 keypad OK')

g.update(page=1,net={'rmnet_ipa0':(True,[],99,99),'qmapmux0.0':(True,['10.0.0.1'],1.2,.004),
                     'wlp1s0':(True,[],.07,0)},
         devices={'qrtr0':('gsm','connected'),'wlp1s0':('wifi','connected')},
         mobile_interfaces={'qrtr0':'qmapmux0.0'},wireless={'qrtr0':('Telia FI','57')})
assert g['rows']()[-1]==('qrtr0',True,['10.0.0.1'],1.2,.004)
assert len(g['overview_links']())==2
assert g['overview_links']()[1]==('cell','qrtr0',True,'57')
assert [g['rate'](r) for r in (0,.0001,.004,1.2,1100)]==[
    '0 bit/s','100 bit/s','4.0 kbit/s','1.2 Mbit/s','1.1 Gbit/s']
g['render']()
g['devices']['qrtr0']=('gsm','disconnected')
g['net'].pop('qmapmux0.0')
assert [r[0] for r in g['rows']()]==['wlp1s0']
assert [r[1] for r in g['overview_links']()]==['wlp1s0']
g['page']=0
g['render']()
print('Mobile signal, merged interfaces and transfer rates OK')

rates=g['wifi_rates']([' rx bitrate: 39.0 MBit/s VHT-MCS 2','tx bitrate: 108.0 MBit/s',
                       'tx bitrate: unknown MBit/s','rx bitrate: 2 nonsense'])
assert rates=={'rx':39,'tx':108}
assert [g['link_rate'](v) for v in (0,100,1000,2500)]==['–','100 Mbps','1 Gbps','2.5 Gbps']
g['net'].update(eth0=(True,[],1,2),zt0=(True,[],1,2))
g['devices'].update(eth0=('ethernet','connected'),zt0=('tun','connected'))
g['link_speeds']={'eth0':{'link':1000},'wlp1s0':rates}
assert g['physical_rates']()==(1.07,2)
g['render']()
g.update(page=1,offset=0)
g['render']()
g['render'](g['limit']())
print('Physical traffic, Wi-Fi PHY and gigabit link speed OK')

# Switch using the real button but leave the user's saved orientation alone.
with TemporaryDirectory() as tmp:
    state = Path(tmp)/'dashboard/orientation'
    g.update(page=0,offset=0,modal=None,orientation_file=state)
    g['orient'](270)
    tap(145,42)
    assert state.read_text().strip()=='0' and g['portrait']
    assert g['touch_point'](822,1920,1644,3840)==(274,640)
    for i in range(6):
        choose_tab(i)
        assert g['page']==i
        for distance in (0,g['limit']()):
            s=g['render'](distance)
            assert (s.get_width(),s.get_height())==(548,1280)
    choose_tab(4)
    assert g['limit']()>0 and g['rows']()[:3]==[('Akun teho',),('USB-tulo',),('Lämpötilat',)]
    drag=g['Drag']()
    drag.feed(0,1,700,2450)
    drag.feed(20000000,2,700,2150)
    assert g['offset']==100
    drag.feed(40000000,3,700,1850)
    assert g['offset']==200 and drag.coast(.016)
    drag.feed(50000000,1,1500,2000)
    drag.feed(80000000,3,300,2000)
    assert g['page']==5
    choose_tab(0)
    assert g['page']==0 and g['offset']==0
    for x,y,kind in [(95,180,'cpu'),(380,180,'ram'),(300,420,'disk')]:
        tap(x,y)
        assert g['modal']==(kind,)
        g['render']()
        tap(478,300)
    assert not g['modal']
    calls=[]
    g['share']=calls.append
    tap(155,280)
    assert g['page']==0 and not g['modal']
    tap(430,646)
    assert calls==['show']
    g['modal']=('wifi',dict(ap=False,name='Test',matrix=[[False]*41 for _ in range(41)]))
    g['render']()
    tap(240,936)
    assert g['modal']==('wifi-confirm',)
    g['render']()
    tap(240,835)
    assert calls==['show','start']
    g.update(modal=None,net={'wlan0':(True,['10.1.1.1','fd00::1'],1.2,2.1)},
             devices={'wlan0':('wifi','connected')},change_link=lambda *args:calls.append(args))
    tap(180,700)
    assert g['page']==1
    tap(448,212)
    assert g['modal']==('network','wlan0','disconnect')
    g['render']()
    tap(103,920)
    assert not g['modal'] and len(calls)==2
    tap(448,212)
    tap(411,920)
    assert calls[-1]==('wlan0','disconnect')
    g['modal']=('sim','pin3')
    tap(103,542)
    assert bytes(g['pin_digits'])==b'1'
    g['render']()
    tap(478,300)
    assert not g['modal'] and not g['pin_digits']
    choose_tab(3)
    g['logs']=[(123,'Test','Rivi',6)]*20
    tap(82,182)
    assert g['modal'][0]=='log'
    g['render']()
    tap(478,300)
    tap(145,42)
    assert state.read_text().strip()=='90' and not g['portrait']
    assert g['render']().get_width()==1280 and g['page']==3
print('Portrait, persistent rotation, touch, scroll, tabs and dialogs OK')

from unittest.mock import patch, Mock
import subprocess

with TemporaryDirectory() as tmp:
    state = Path(tmp)/'orientation'
    g.update(page=5,orientation_file=state,modal=None)
    for old,degrees in [('portrait',0),('landscape',90),('unknown',0)]:
        state.write_text(old)
        g['load_settings']()
        assert g['angle']==degrees
    def choose(key):
        g['offset'] = min(g['settings_limit'](),g['settings_cards']()['sensors'][1]-g['top']) if key in g['group_titles'] else 0
        for k,x,y,w,h in g['settings_controls'](g['settings_cards'](g['offset'])):
            if k==key:
                tap(x+w/2,y+h/2)
                return
        raise AssertionError(key)
    cairo = g['cairo']
    ctx = cairo.Context(cairo.ImageSurface(cairo.FORMAT_RGB24,1,1))
    for degrees in (90,180,270,0):
        choose(degrees)
        assert int(state.read_text())==degrees and not g['transition']
        g['load_settings']()
        assert g['angle']==degrees and g['portrait']==(degrees%180==0)
        g['screen_transform'](ctx)
        for x,y in [(10,20),(g['W']-10,g['H']-20),(190,407)]:
            px,py = ctx.user_to_device(x,y)
            assert 0<px<1096 and 0<py<2560
            tx,ty = g['touch_point'](px*1.5,py*1.5,1644,3840)
            assert abs(tx-x)<.001 and abs(ty-y)<.001
        # Both event sources must activate the same settings row.
        g['offset'] = min(g['settings_limit'](),g['settings_cards']()['sensors'][1]-g['top'])
        _,x,y,w,h = list(g['settings_controls'](g['settings_cards'](g['offset'])))[4]
        px,py = (round(n*1.5) for n in ctx.user_to_device(x+w/2,y+h/2))
        drag = g['Drag']()
        drag.feed(0,1,px,py)
        drag.feed(10000000,3,px,py)
        assert 'power' not in g['visible_groups']
        finger = g['Finger'](1643,3839)
        for event in [(3,57,1),(3,53,px),(3,54,py),(0,0,0),(3,57,-1),(0,0,0)]:
            finger.feed(*event)
        assert 'power' in g['visible_groups']
        for i in range(6):
            g['page']=i
            g['render']()
    for key in ('temperature','motion','power'):
        choose(key)
        g['load_settings']()
        assert key not in g['visible_groups']
        g['navigate'](4)
        g['render']()
        assert (g['temperatures'] in g['rows']())==('temperature' in g['visible_groups'])
        assert (('Gyroskooppi',) in g['rows']())==('motion' in g['visible_groups'])
        assert (('USB-tulo',) in g['rows']())==('power' in g['visible_groups'])
        g['navigate'](5)
    g['navigate'](4)
    assert not g['rows']() and not g['poll_sensors'](999)
    tap(100,280)
    assert g['page']==5
    choose('power')
    with patch.dict(g,ensure_ssc_stream=Mock(),speaker_ready=Mock(is_file=lambda:False)):
        g['read_slow_sensors']()
        g['ensure_ssc_stream'].assert_not_called()
        assert set(g['sensor_results'].pop())==set(g['power_cards'])
    state.with_name('sensors.json').write_text('["invalid"]')
    g['load_settings']()
    assert g['visible_groups']==set(g['group_titles'])
print('Four orientations, display and both input paths, sensor filters and persistence OK')

# The overview ignores folded state and infra containers. A card tap expands
# only the selected group and scrolls to it, including on later sheets.
with patch.dict(g, page=0,modal=None,pod_error=False,pod_sheet=0,collapsed_pods=set()):
    for angle in (0,90,180,270):
        g['orient'](angle)
        g.update(page=0,offset=0,pod_sheet=0,pods=[dict(Name='Demo',Id='one',Status='Running')],
                 containers=[dict(Pod='one',State='running',Names=['api']),
                             dict(Pod='one',State='running',IsInfra=True),
                             dict(Pod='one',State='exited',Names=['db'])])
        folded = g['collapsed_pods']
        folded.add(('Podi','Demo'))
        group, = g['overview_groups']()
        assert group[:4]==('Podi','Demo','degraded',1) and len(group[4])==2
        g['containers'][2].update(State='running',Status='Up (unhealthy)')
        assert g['overview_groups']()[0][2:4]==('degraded',1)
        g['render']()
        x,y,w,h = g['pod_card_rect']()
        tap(x+w/2,y+h-10)
        assert g['page']==2 and ('Podi','Demo') not in folded
        g.update(page=0,pods=[dict(Name=str(i),Id=str(i),Status='Running') for i in range(7)],
                 containers=[dict(Pod=str(i),State='running',Names=['api']) for i in range(7)])
        folded.update([('Podi','0'),('Podi','4')])
        for _ in range(2 if g['portrait'] else 1):
            g['render']()
            tap(x+w-52,y+28)
        g['render']()
        tap(x+80,y+78)
        assert g['page']==2 and ('Podi','4') not in folded and ('Podi','0') in folded
        assert any(row[:2]==('Podi','4') for _,_,row in g['layout'](g['offset']))
        g.update(page=0,pod_error=True)
        g['render']()
        assert not g['pod_targets']
        g.update(pod_error=False,pods=[],containers=[dict(Names=['solo'],State='running')])
        assert g['overview_groups']()[0][:4]==('Ryhmä','Itsenäiset kontit','running',1)
        folded.clear()
print('Overview Podman status, paging, expansion and scroll OK')

cid = 'a'*64
pod_list = [dict(Name='Demo',Status='Running',Id='p1'),
            dict(Name='Another',Status='Stopped',Id='p2')]
members = [dict(Names=['Test'],State='running',Id=cid,Pod='p1',PodName=''),
           dict(Names=['Single'],Id='standalone',Pod=''),
           dict(Names=['Other'],Id='other',Pod='p2'),
           dict(Names=['Cache'],Id='cache',PodName='Demo')]
grouped = g['pod_rows'](pod_list,members)
assert [r[1] for r in grouped]==['Another','Other','Demo','Cache','Test',
                                  'Itsenäiset kontit','Single']
assert [r[3] for r in grouped]==[None,'other',None,'cache',cid,None,'standalone']
assert [(r[1],r[4]) for r in g['pod_rows'](pod_list,[])]==[('Another',0),('Demo',0)]
assert g['pod_rows']([],members[:1])[1][3]==cid
g.update(page=2,pod_error=False,pods=pod_list,containers=members,offset=0)
for angle in (0,90,180,270):
    g['orient'](angle)
    g['offset']=g['limit']()
    g['render']()
    y,h,row=list(g['layout'](g['offset']))[-1]
    assert row[3]=='standalone'
    tap(400,y+h//2)
    assert g['log_target']==('standalone','Single')
    tap(80,115)
g.update(pods=pod_list[:1],containers=members[:1],offset=0)
print('Pod membership, independent containers, group order and scrolled log selection OK')
for angle in (0,90):
    g['orient'](angle)
    tap(400,200)
    assert not g['log_target'] and len(g['rows']())==1
    g['render']()
    g['navigate'](1)
    g['navigate'](2)
    assert len(g['rows']())==1
    tap(400,200)
    assert len(g['rows']())==2
    x,y,w,h=g['restart_rect'](g['top']+g['height'](g['rows']()[0]))
    with patch.dict(g,begin_restart=Mock()):
        tap(x+10,y+20)
        assert g['modal']==('restart',cid,'Test')
        g['render']()
        tap(100,755) if g['portrait'] else tap(510,400)
        assert not g['modal']
        g['begin_restart'].assert_not_called()
        tap(x+10,y+20)
        tap(370,755) if g['portrait'] else tap(750,400)
        g['begin_restart'].assert_called_once_with((cid,'Test'))
    tap(400,300)
    target = g['log_target']
    assert target==(cid,'Test')
    g['render']()
    raw = b'2026-12-19T13:15:21.123456000+02:00 \x1b[31mTest\x1b[0m\x00\n'
    result = Mock(stdout=raw*105 + b'X'*1300+b'\n')
    with patch.object(subprocess,'run',return_value=result) as run:
        g['poll_container'](100)
        g['log_worker'].join()
        assert g['poll_container'](101)
        run.assert_called_once()
        assert run.call_args.args[0]==['podman','logs','--timestamps','--tail','100',cid]
    g['render']()
    assert len(g['rows']())==100 and g['log_lines'][1]==('19.12.  13:15:21','Test')
    assert len(g['rows']()[0][1])>1 and g['log_lines'][0][1].endswith('…')
    g['gesture']((400,405),(400,195))
    assert g['offset']>0
    g['render']()
    tap(g['W']-80,115)
    assert g['offset']==0
    tap(80,115)
    assert not g['log_target'] and not g['log_lines']
    tap(400,300)
    g['log_results'].append((target,[('','Old')],''))
    with patch.object(subprocess,'run',side_effect=subprocess.TimeoutExpired('podman',4)):
        assert not g['poll_container'](110) and not g['log_lines']
        g['log_worker'].join()
        assert g['poll_container'](111) and 'ei voitu' in g['log_status']
        g['render']()
    g['navigate'](3)
    assert not g['log_target']
    g['navigate'](2)
with patch.object(subprocess,'run') as run:
    g['read_container_log'](('--help','Invalid'))
    run.assert_not_called()
print('Podman container selection, log wrapping, scrolling, stale results and errors OK')
with patch.object(subprocess,'run') as run:
    g['restart_container'](('--help','Invalid'))
    run.assert_not_called()
    g['restart_container']((cid,'Test'))
    assert run.call_args.args[0]==['podman','restart',cid]
    run.side_effect=subprocess.TimeoutExpired('podman',420)
    g['restart_container']((cid,'Test'))
    assert 'Aikakatkaisu' in g['restart_results'].pop()[1]
    g['restart_results'].clear()
print('Pod folding, restart confirmation, ID validation and timeouts OK')

with TemporaryDirectory() as tmp:
    state = Path(tmp)/'config/orientation'
    runtime = Path(tmp)/'run/idle'
    g.update(page=5,orientation_file=state,idle_runtime=runtime,modal=None)
    g['load_settings']()
    def choose_idle(index,value):
        for row,v,x,y,w,h,enabled in g['idle_buttons']():
            if row==index and v==value:
                tap(x+w/2,y+h/2)
                return
        raise AssertionError((index,value))
    for angle in (0,90,180,270):
        g['orient'](angle)
        x,y,w,h = g['settings_cards']()['dim']
        tap(x+w/2,y+h/2)
        assert g['dim_menu']
        g['render']()
        choose_idle(0,600)
        choose_idle(1,300)
        choose_idle(2,50)
        assert runtime.read_text()=='600 300 50\n'
        choose_idle(0,300)
        assert g['idle_settings']==(300,120,50)
        choose_idle(0,30)
        choose_idle(1,60)  # disabled when longer than half of the timeout
        assert runtime.read_text()=='30 15 50\n'
        choose_idle(1,0)
        choose_idle(2,80)
        assert runtime.read_text()=='30 0 50\n'
        choose_idle(0,0)
        g['render']()
        assert runtime.read_text()=='0 0 50\n'
        choose_idle(0,120)
        choose_idle(1,10)
        choose_idle(2,30)
        assert runtime.read_text()==state.with_name('idle').read_text()=='120 10 30\n'
        tap(g['W']-85,111)
        assert g['idle_settings']==g['idle_defaults']
        choose_idle(0,120)
        choose_idle(1,15)
        tap(90,111)
        assert not g['dim_menu']
        g['load_settings']()
        assert g['idle_settings']==(120,15,20)
    state.with_name('idle').write_text('0 900 -1\n')
    g['load_settings']()
    assert g['idle_settings']==g['idle_defaults']
print('Dashboard dimming, timeout, brightness, disabled controls and defaults OK')

# Sysfs brightness is supplied only by the tty1 service. Mock both the
# descriptor and the file operations even when testing on the phone.
import os
with patch.dict(os.environ,LISTEN_PID=str(os.getpid()),LISTEN_FDNAMES='care:brightness'):
    assert g['service_fd']('care')==3 and g['service_fd']('brightness')==4
    with patch.object(os,'pwrite',side_effect=lambda fd,data,pos:len(data)) as write, \
         patch.object(os,'pread',return_value=b'179\n') as read_level:
        g.update(page=5,dim_menu=True,level_due=0,brightness=None)
        assert g['sync_brightness'](1) and g['brightness']==179
        read_level.return_value=b'307\n'
        assert g['sync_brightness'](2) and g['brightness']==307
        write.assert_not_called()
        for angle in (0,90,180,270):
            g['orient'](angle)
            g['screen_transform'](ctx)
            x,y,w = g['slider']()
            sweep = []
            for px in range(int(w)+1):
                g['move_slider'](x+px)
                sweep.append(g['requested_level'])
            assert sweep[0]==32 and sweep[-1]==2047 and sweep==sorted(sweep)
            for px in reversed(range(int(w)+1)):
                g['move_slider'](x+px)
                assert g['requested_level']==sweep[px]
            g['requested_level']=None
            def physical(ratio):
                return [round(n*1.5) for n in ctx.user_to_device(x+w*ratio,y)]
            drag = g['Drag']()
            assert drag.feed(0,1,*physical(.5))
            assert drag.feed(10000000,2,*physical(.75))
            assert drag.feed(20000000,3,*physical(1.03))
            assert g['page']==5 and g['dim_menu'] and g['requested_level']==2047
            g['sync_brightness'](3)
            write.assert_called_with(4,b'2047',0)
            finger = g['Finger'](1643,3839)
            x1,y1=physical(.8)
            x2,y2=physical(-.03)
            for event in [(3,57,1),(3,53,x1),(3,54,y1),(0,0,0),
                          (3,53,x2),(3,54,y2),(0,0,0),(3,57,-1),(0,0,0)]:
                finger.feed(*event)
            g['sync_brightness'](4)
            write.assert_called_with(4,b'32',0)
            assert g['page']==5 and g['dim_menu'] and not g['requested_level']
            g['render']()
        write.side_effect = PermissionError()
        tap(x+w/2,y)
        g['sync_brightness'](5)
        assert g['brightness'] is None and not g['requested_level']
    with patch.dict(os.environ,LISTEN_FDNAMES='brightness'):
        assert g['service_fd']('brightness')==3 and g['service_fd']('care') is None
print('Brightness slider, key changes, bounds, unavailable device and fd naming OK')

# Use a simulated pair. An idle, unprovisioned or hidden card must not
# launch a reader. A fault snapshot intentionally returns exit code 1.
def channel(peak):
    flags = dict.fromkeys(('CSPL_STATE','CSPL_ERRORNO','BDLOG_OVER_TEMP_COUNT',
                           'BDLOG_OVER_EXC_COUNT','BDLOG_ABNORMAL_MUTE'),0)
    return dict(calibrated=True,events=flags,raw={'BDLOG_MAX_EXC':peak})

data = dict(state='running',channels=dict(L=channel(20166),R=channel(32830)))
active = g['decode_speakers'](data,0)
assert active==('Käynnissä',[('Kalibroitu',20166),('Kalibroitu',32830)])
data['channels']['R']['events']['BDLOG_OVER_EXC_COUNT']=1
warning = g['decode_speakers'](data,0)
assert warning[0]==warning[1][1][0]=='Liikevaroitus'
data['state']='fault'
data['channels']['R']['events']['CSPL_ERRORNO']=1
fault = g['decode_speakers'](data,1)
assert fault[0]==fault[1][1][0]=='Suojausvirhe'
assert g['decode_speakers'](data,0)==('Ei tietoja',())
data['channels']['L']['calibrated']=False
assert g['decode_speakers'](data,1)[1][0][0]=='Ei kalibroitu'
data['channels']['R']['raw']['BDLOG_MAX_EXC']=-1
assert g['decode_speakers'](data,1)==('Ei tietoja',())
with patch.object(Path,'glob',return_value=('left','right')), patch.object(subprocess,'run') as cmd:
    with patch.dict(g,read=lambda _: 'suspended'):
        assert g['speaker_readings']()==('Lepotila',())
        cmd.assert_not_called()
    with patch.dict(g,read=lambda _: 'active'):
        for raw in (b'{',b'{}',b'{"state":"running","channels":{}}'):
            cmd.return_value=Mock(returncode=0,stdout=raw)
            assert g['speaker_readings']()==('Ei tietoja',())
        cmd.side_effect=subprocess.TimeoutExpired('status',2)
        assert g['speaker_readings']()==('Ei tietoja',())

with patch.dict(g,page=4,visible_groups={'power'},sensor_values={},offset=0,
                sensor_readings=lambda **_: {'Akun teho':(None,'W','')},
                speaker_ready=Mock(is_file=lambda:True),speaker_readings=Mock(return_value=active)), \
        patch.object(g['os'],'access',return_value=True):
    g['read_slow_sensors'](False)
    g['speaker_readings'].assert_not_called()
    g['update_sensors'](g['sensor_results'].pop())
    assert g['speakers'] in g['rows']()
    g['read_slow_sensors'](True)
    g['speaker_readings'].assert_called_once()
    g['update_sensors'](g['sensor_results'].pop())
    assert g['sensor_values']['Kaiuttimet'][2]==active[1]
    with patch.dict(g,language='en',volume_worker=Mock(),volume_value=(20,43),modal=None):
        for angle in (0,90,180,270):
            g['orient'](angle)
            g['offset']=g['limit']()
            yy=next(y for y,h,row in g['layout'](g['offset']) if row==g['speakers'])
            for op,x,y,w,h in g['volume_buttons'](yy):
                assert g['top']<=y and y+h<=g['bottom'] and x+w<=g['W']
                point=(x+w//2,y+h//2)
                for state,target,allowed in [('Lepotila',20,True),('Käynnissä',20,True),
                        ('Suojausvirhe',20,op=='down'),('Lepotila',0,op=='up'),
                        ('Lepotila',43,op=='down')]:
                    g['update_sensors']({'Kaiuttimet':(state,'dsp',())})
                    with patch.dict(g,volume_job=None,volume_value=(target,43),volume_due=10):
                        g['gesture'](point,point)
                        assert bool(g['volume_job'])==allowed
                        if allowed:
                            assert g['volume_job'][0]==op
                            g['volume_job'][1].result.return_value=(19,43)
                            assert g['poll_volume'](1) and g['volume_value']==(19,43)
            for state,channels in (active,fault,('Lepotila',()),('Ei tietoja',())):
                g['update_sensors']({'Kaiuttimet':(state,'dsp',channels)})
                for code in g['languages']:
                    g['language']=code
                    g['render']()
    g['speaker_readings'].assert_called_once()
    g['visible_groups']={'temperature'}
    g['read_slow_sensors'](True)
    g['speaker_readings'].assert_called_once()
    assert g['speakers'] not in g['rows']()
    g['update_sensors'](g['sensor_results'].pop())
    assert 'Kaiuttimet' not in g['sensor_values']
print('Speaker visibility, idle, stale readings, channel faults and layouts OK')

# Animations and scroll must never synchronously query sensors or storage.
with patch.dict(g,read=Mock(side_effect=AssertionError('blocking read during render'))), \
        patch.object(g['psutil'],'virtual_memory',side_effect=AssertionError('memory probe')), \
        patch.object(g['psutil'],'disk_usage',side_effect=AssertionError('disk probe')):
    for angle in (0,90):
        g['orient'](angle)
        for i in range(6):
            g.update(page=i,modal=None)
            g['render']()
print('All six pages render without sensor or storage polling')

# Compare the two pieces of the sliding image and the stationary navigation
# with the source frames. A preview must not select a tab or alter its state.
for degrees in (0,90,180,270):
    g['orient'](degrees)
    g['screen_transform'](ctx)
    w,h = g['W'],g['H']
    def raw(x,y):
        return [round(n*1.5) for n in ctx.user_to_device(x,y)]
    def line(surface,y):
        return bytes(surface.get_data()[y*w*4:(y+1)*w*4])
    for page in range(6):
        g.update(page=page,transition=None,modal=None,dim_menu=page==5,offset=54 if page==3 else 0)
        origin = g['render']()
        state = (g['page'],g['offset'],g['dim_menu'],g['log_target'],g['last_poll'])
        drag = g['Drag']()
        x,y = w//2,220
        drag.feed(0,1,*raw(x,y))
        assert not drag.feed(5_000_000,2,*raw(x+2,y))
        for dx in (-34,-54,42):
            assert drag.feed(10_000_000,2,*raw(x+dx,y))
            view = drag.slide_frame(origin)
            assert drag.sliding and not drag.scrolling
            assert (g['page'],g['offset'],g['dim_menu'],g['log_target'],g['last_poll'])==state
            assert line(view,40)==line(origin,40)
            for row in (102,220,418):
                here,there = line(origin,row),line(drag.preview.new,row)
                split = -4*dx
                assert line(view,row)==(here[split:]+there[:split] if dx<0 else there[split:]+here[:split])
        assert drag.feed(30_000_000,3,*raw(x,y))
        assert not drag.sliding and g['transition'][0]=='return'
        assert (g['page'],g['offset'],g['dim_menu'],g['log_target'],g['last_poll'])==state
        anim = g['Animation'](origin,origin,g['transition'])
        assert line(anim.compose(anim.initial),220)==line(view,220)
        assert anim.step(anim.start+.2) is origin
        for direction in (1,-1):
            g.update(page=page,dim_menu=False,transition=None)
            drag.feed(40_000_000,1,*raw(x,y))
            drag.feed(50_000_000,2,*raw(x-120*direction,y))
            drag.slide_frame(origin)
            assert drag.feed(60_000_000,3,*raw(x-155*direction,y))
            assert g['page']==(page+direction)%6 and g['offset']==0
            anim = g['Animation'](origin,g['render'](),g['transition'])
            assert abs(anim.initial-120/w)<.001
    g.update(page=3,logs=[(0,'Test','Scroll',6)]*50,offset=0,modal=None,transition=None)
    drag = g['Drag']()
    finger = g['Finger'](1643,3839,drag)
    def report_point(stamp,x,y,tracking=None):
        if tracking is not None:
            finger.feed(3,57,tracking)
        u,v = raw(x,y)
        finger.feed(3,53,u)
        finger.feed(3,54,v)
        return finger.feed(0,0,0,stamp)
    report_point(0,230,340,12)
    assert report_point(25_000_000,230,290)
    assert drag.scrolling and g['offset']==50
    assert report_point(35_000_000,230,290,-1) and drag.coast(.016)
    report_point(60_000_000,230,230,13)
    report_point(70_000_000,230,230,-1)
    assert g['modal'] is None and not drag.coast(.016)
    report_point(90_000_000,230,230,14)
    assert report_point(110_000_000,110,230) and drag.sliding
    assert finger.feed(0,3,0) and not drag.sliding and drag.start is None
    assert g['page']==3
print('Live tab swipes, reversal, cancellation, wraparound and both input sources OK')

def travel(dt,n):
    g.update(offset=100)
    drag = g['Drag']()
    drag.speed = 700
    for _ in range(n):
        drag.coast(dt)
    return g['offset']
assert travel(.001,160)==travel(.016,10)==travel(.032,5)==167
print('Inertial travel independent of timer wakeups OK')

# Prepare only public tab contents. No temporary modal can be cached.
g.update(page=0,offset=0,modal=None,dim_menu=False,notice_until=0)
g['orient'](0)
drag = g['Drag']()
origin = g['render']()
now = g['time'].monotonic()
with patch.dict(g,render=Mock(wraps=g['render'])):
    g['modal']=('sim','pin3')
    drag.prepare(now)
    g.update(modal=None,notice_until=now+1)
    drag.prepare(now)
    assert not drag.neighbours
    g.update(notice_until=0)
    for _ in range(3):
        drag.prepare(now)
    assert len(drag.neighbours)==2 and g['render'].call_count==2
    drag.contact(0,1,(300,255))
    drag.contact(10_000_000,2,(200,255))
    drag.slide_frame(origin)
    assert g['render'].call_count==2
    drag.cancel()
    drag.prepare(now+6)
    assert g['render'].call_count==3
    g['orient'](180)
    drag.contact(0,1,(300,255))
    drag.contact(10_000_000,2,(200,255))
    drag.slide_frame(origin)
    assert g['render'].call_count==4
    g['language']='fi'
    drag.cancel()
    drag.prepare(now+7)
    assert g['render'].call_count==5
print('Adjacent tab cache, expiry, rotation and modal exclusion OK')

# The retained panel driver is opt-in. Accept only direct touch devices.
from unittest.mock import Mock, patch
for name, direct, accepted in (("Samsung AC3792", True, True), ("s6sy761", True, True),
                                ("Samsung AC3792", False, False), ("other", True, False)):
    device = Mock()
    device.name = name
    device.input_props.return_value = [g["evdev"].ecodes.INPUT_PROP_DIRECT] if direct else []
    with patch.object(g["evdev"], "list_devices", return_value=["event"]), \
         patch.object(g["evdev"], "InputDevice", return_value=device):
        assert g["touchscreen"]() is (device if accepted else None)
        assert device.close.called == (not accepted)

# The settings list scrolls within the page chrome. Its submenus stay fixed.
with patch.dict(g,page=5,modal=None,dim_menu=False,info_menu=False,
                language_menu=False,limit_pending=None):
    for rotation in (0,90,180,270):
        g['orient'](rotation)
        maximum = g['limit']()
        top,bottom = g['top'],g['bottom']
        assert maximum>0
        cards = g['settings_cards']()
        assert len({(x,w) for x,y,w,h in cards.values()})==1
        assert list(cards)==['language','rotation','dim','limit','airplane','sensors','info']
        for key,(x,y,w,h) in cards.items():
            assert 0<=x<x+w<=g['W'] and top<=y<y+h<=bottom+maximum
            for other,(a,b,c,d) in cards.items():
                assert key==other or x+w<=a or a+c<=x or y+h<=b or b+d<=y
        drag = g['Drag']()
        def pull(y,amount):
            for i,dy in enumerate((0,amount//2,amount)):
                drag.contact(20_000_000*i,i+1,(130,y-dy))
        pull(top-8,90)
        assert not g['offset'] and not drag.coast(.016)
        pull(bottom-20,90)
        assert g['offset']==90 and drag.coast(.016) and g['offset']>90
        assert not g['settings_detail']() and not g['modal']
        for _ in range(4):
            pull(bottom-16,bottom-top-24)
        assert g['offset']==maximum
        assert not drag.coast(.016)
        x,y,w,h = g['settings_cards'](maximum)['info']
        assert y+h==bottom
        g['settings_tap'](x+20,bottom)
        assert not g['info_menu']
        g['settings_tap'](x+20,bottom-10)
        assert g['info_menu']
        pull(bottom-20,-60)
        assert g['offset']==maximum
        g['settings_tap'](60,120)
        assert not g['info_menu'] and g['offset']==maximum
        for code in g['languages']:
            g['language']=code
            for scroll in (0,maximum//2,maximum):
                g['render'](scroll)
        for _ in range(4):
            pull(top+10,-(bottom-top-24))
        assert g['offset']==0 and not g['settings_detail']()
        g['gesture']((320,250),(130,250))
        assert g['page']!=5
        g['navigate'](5)
print('Settings geometry, clipped taps, inertia, last row and submenu return OK')


# Both pages must follow carrier and NM state, even with cached SSID and signal.
for angle in (0,90,180,270):
    g['orient'](angle)
    g.update(page=1,modal=None,connect_menu=False,offset=0,pending=None,
             net={'usb0':(False,[],1,1),'wlan0':(True,['10.1.1.1'],1,2)},
             devices={'wlan0':('wifi','connected'),'usb0':('ethernet','unmanaged'),
                      'eth0':('ethernet','connected'),'p2p':('wifi-p2p','disconnected')},
             wireless={'wlan0':('Example','87')})
    assert g['active_ssid']()=='Example' and g['physical_rates']()==(1,2)
    assert [r[1] for r in g['overview_links']()]==['wlan0']
    g['devices']['wlan0']=('wifi','disconnected')
    assert not g['active_ssid']() and not g['overview_links']() and not g['rows']()
    assert g['physical_rates']()==(0,0)
    x,y,w,h=g['connect_button']()
    assert not g['connect_hit'](x+w,y) and g['connect_hit'](x+w-1,y+h-1)
    g['gesture']((x,y),(x,y))
    assert g['connect_menu'] and g['rows']()==[('wlan0',False,[],0,0)]
    g['render']()
    g['navigate'](0)
    assert not g['connect_menu'] and not g['overview_links']()
    g['devices']['wlan0']=('wifi','connected')
    g['net']['usb0']=(True,[],0,0)
    assert {r[0] for r in g['view_rows'](1)}=={'wlan0','usb0'}
    g['net'].pop('wlan0')
    assert not g['active_ssid']() and [r[1] for r in g['overview_links']()]==['usb0']
    g['net']['zt0']=(True,['10.2.3.4'],5,5)
    g['devices']['zt0']=('tun','connected (externally)')
    assert set(g['connections']())=={'usb0','zt0'}
print('Active links, stale radio data, reconnect controls and hotplug OK')
