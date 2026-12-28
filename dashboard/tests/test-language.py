# SPDX-License-Identifier: GPL-2.0-only
"""Render language controls without opening the framebuffer or contacting services."""
import hashlib
import os
import runpy
from unittest.mock import patch
import tempfile
from pathlib import Path

app = runpy.run_path(str(Path(__file__).resolve().parents[1]/'pdx-dashboard'))
g = app['render'].__globals__
assert g['software']['kernel']==os.uname().release
assert g['software']['build']==os.uname().version
assert g['software']['revision']==hashlib.sha256(Path(g['__file__']).read_bytes()).hexdigest()[:12]
with patch('platform.freedesktop_os_release', side_effect=OSError):
    assert g['software_info']()['distro']=='Linux'
with patch('platform.freedesktop_os_release', return_value={'ID':'fedora','VERSION_ID':'99'}):
    assert g['software_info']()['short']=='Fedora 99'

with tempfile.TemporaryDirectory() as folder:
    state = Path(folder)/'language'
    g.update(orientation_file=state.with_name('orientation'),page=5)
    for invalid in ('unknown','../', 'EN', ''):
        state.write_text(invalid)
        g['load_settings']()
        assert g['language']=='en' and g['tr']('Asetukset')=='Settings'
    for angle in (0,90,180,270):
        for code,name in g['languages'].items():
            g['orient'](angle)
            x,y,w,h = g['settings_cards']()['language']
            assert x+w==(528 if g['portrait'] else 1244)
            g['settings_tap'](x+w, y+h/2)
            assert not g['language_menu']
            g['settings_tap'](x+1,y+h/2)
            assert g['language_menu']
            menu = g['render']()
            for item,x,y,w,h in g['language_choices']():
                assert 0<=x<x+w<=g['W'] and 150<=y<y+h<=g['H']
                if item==code:
                    g['settings_tap'](x+w/2,y+h/2)
                    break
            assert g['language']==code and not g['language_menu']
            assert state.read_text().strip()==code
            g['render']()
            g['offset'] = g['settings_limit']()
            x,y,w,h = g['settings_cards'](g['offset'])['info']
            assert 0<=x<x+w<=g['W'] and g['top']<=y<y+h<=g['bottom']
            for _,a,b,c,d in g['settings_controls'](g['settings_cards'](g['offset'])):
                assert b+d<=y or y+h<=b or a+c<=x or x+w<=a
            g['settings_tap'](x+w/2,y+h/2)
            assert g['info_menu'] and g['tr']('Järjestelmätiedot')
            g['render']()
            g['settings_tap'](60,120)
            assert not g['info_menu']
            g['settings_tap'](x+w/2,y+h/2)
            g['navigate'](5)
            assert not g['info_menu']
            g['dim_menu']=True
            g['render']()
            g['dim_menu']=False
            g['load_settings']()
            assert g['language']==code
    for code,entries in g['catalog'].items():
        g['language']=code
        for key,text in entries.items():
            assert g['caption'](key)==text, (code,key)
            assert not g['text_layout'](text,21,False).get_unknown_glyphs_count(),(code,text)
        assert g['caption']('123.45.67.89')=='123.45.67.89'
    g['settings_tap'](g['W']-150,112)
    g['settings_tap'](60,120)
    assert not g['language_menu']
print('Language selection, glyphs, fallback, persistence and both layouts OK')
