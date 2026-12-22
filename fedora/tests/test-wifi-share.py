# SPDX-License-Identifier: GPL-2.0-only
"""Run without privileges. Never talk to NetworkManager or load real credentials."""
from pathlib import Path
import runpy
import tempfile
import uuid

g = runpy.run_path(str(Path(__file__).resolve().parents[1].joinpath('pdx-wifi-share')))['start'].__globals__
payload = g['payload']
assert payload('a;b,c:d', r'a\b"c', 'wpa-psk', False) == r'WIFI:T:WPA;S:a\;b\,c\:d;P:a\\b\"c;;'
assert payload('Ää', 'test1234', 'sae', True) == 'WIFI:T:SAE;S:Ää;P:test1234;H:true;;'
for mode,key in [('wpa-eap','test1234'),('wpa-psk','')]:
    try:
        payload('ssid',key,mode,False)
    except ValueError:
        continue
    raise AssertionError('unsupported profile')

old = str(uuid.uuid4())
current = old
keys = set()


def fake(*args):
    global current,hot
    if 'WIFI-PROPERTIES.AP' in args:
        return 'yes'
    if 'GENERAL.CON-UUID' in args:
        return current
    if 'connection.id' in args:
        return 'pdx-hotspot'
    if args[:2] == ('con','load'):
        data = profile.read_text()
        assert 'method=shared' in data and 'autoconnect=false' in data
        hot = data.split('uuid=')[1].splitlines()[0]
        key = data.split('psk=')[1].splitlines()[0]
        assert len(key)>=20 and key not in keys
        keys.add(key)
    elif args[:2] == ('con','up'):
        current = args[3]
        if fail and current==hot:
            raise RuntimeError('test AP error')
    elif args[:2] == ('con','delete'):
        assert args[3]==hot
        current = ''
        profile.unlink()
    elif 'UUID' in args:
        return hot
    else:
        raise AssertionError(args)


with tempfile.TemporaryDirectory() as d:
    base = Path(d)
    profile = base/'profile'
    state = base/'state'
    g.update(base=base,profile=profile,state=state,nm=fake)
    for fail in (False,True):
        try:
            g['start']()
            assert not fail and current==hot
            g['stop']()
        except RuntimeError:
            assert fail
        assert current==old and not profile.exists() and not state.exists()
print('Wi-Fi encoding, password rotation and rollback OK')
