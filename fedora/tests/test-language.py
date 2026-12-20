"""Render language controls without opening the framebuffer or contacting services."""
import runpy
import tempfile
from pathlib import Path

app = runpy.run_path(str(Path(__file__).resolve().parents[1]/'pdx-dashboard'))
g = app['render'].__globals__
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
            g['settings_tap'](g['W']-150,112)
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
