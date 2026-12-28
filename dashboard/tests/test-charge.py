# SPDX-License-Identifier: GPL-2.0-only
"""Simulate charge controls, including confirmation, without touching live state."""
from pathlib import Path
import tempfile
import runpy

g = runpy.run_path(str(Path(__file__).resolve().parents[1]/'pdx-dashboard'))['render'].__globals__
tap = g['settings_tap']
with tempfile.TemporaryDirectory() as d:
    path = Path(d)/'limit'
    g.update(page=5,orientation_file=Path(d)/'orientation',limit_file=path)
    for bad in ('49','101','0','81','80x','60 70',''):
        path.write_text(bad)
        g['load_settings']()
        assert g['charge_limit']==80
    for angle in (0,90,180,270):
        for code in g['languages']:
            path.write_text('80\n')
            g['load_settings']()
            g['language']=code
            g['orient'](angle)
            scroll = g['settings_cards']()['limit'][1]-g['top']
            g['offset'] = min(scroll,g['settings_limit']())
            x,y,w,h=g['settings_cards'](g['offset'])['limit']
            mid = g['W']/2
            assert x+w<=g['W'] and y+h<=g['bottom']
            tap(x+w/2,y+h/2)
            assert g['limit_pending']==80
            for i in range(6):
                tap(mid+163,200)
            assert g['limit_pending']==100
            tap(mid+110,460)
            assert g['limit_confirm'] and path.read_text().strip()=='80'
            g['render']()
            tap(mid-163,200)
            assert not g['limit_confirm']
            tap(mid+110,460)
            tap(mid-140,460)
            assert g['limit_pending'] is None and path.read_text().strip()=='80'
            tap(x+10,y+10)
            tap(mid+163,200)
            tap(mid+110,460)
            tap(mid+110,460)
            g['load_settings']()
            assert g['charge_limit']==85 and path.read_text()=='85\n'
            g['orient'](angle)
            g['offset'] = min(scroll,g['settings_limit']())
            tap(x+10,y+10)
            for i in range(10):
                tap(mid-163,200)
            tap(mid+110,460)
            assert g['charge_limit']==50
            tap(x+10,y+10)
            tap(g['W']-80,118)
            tap(mid+110,460)
            assert g['charge_limit']==80 and g['limit_pending'] is None
print('Charging limit, warning, cancel, save, defaults and bounds OK')
