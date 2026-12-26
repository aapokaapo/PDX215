# SPDX-License-Identifier: GPL-2.0-only
"""Exercise QR events with synthetic matrices, no live connections."""
from pathlib import Path
import runpy
from unittest.mock import Mock

g = runpy.run_path(str(Path(__file__).resolve().parents[1]/'pdx-dashboard'))['share'].__globals__
g['threading'] = Mock()
finish = g['finish_share']
show = g['share']


def link(uid, path):
    finish(('wifi-link',), (uid, path) if uid else ())


def complete(uid, matrix=True, ap=False):
    data = dict(uid=uid, name='test', matrix=[[True]] if matrix else [], ap=ap)
    finish(g['share_busy'], ('wifi', data))


link('', '')
assert not g['share_busy']
show('show')
assert not g['modal'][1]['matrix'] and not g['share_busy']
link('a', '1')
first = g['share_busy']
assert first and g['modal'] is None
# The helper's own secret lookup triggers a profile change.
finish(('wifi-profile',), g['wifi_link'])
show('show')
assert g['modal'] is first
complete('a')
assert g['wifi_cache'] is g['modal']
for _ in range(100):
    g['modal'] = None
    show('show')
    assert g['modal'] is g['wifi_cache']
assert g['threading'].Thread.call_count == 1
finish(('wifi-profile',), g['wifi_link'])
assert g['modal'] is None and g['wifi_cache'] is None
show('show')
old = g['share_busy']
link('a', '2')
complete('a')
assert g['wifi_cache'] is None and g['share_busy'] is not old
complete('a')
assert g['modal'] is g['wifi_cache']
link('b', '3')
assert g['modal'] is None and g['wifi_cache'] is None
link('', '')
complete('b')
assert not g['share_busy'] and g['wifi_cache'] is None
link('c', '4')
complete('c', matrix=False)
assert g['wifi_cache'] is None and g['modal'] is None
show('show')
complete('c')
show('start')
assert not g['wifi_cache']
link('', '')
link('hotspot', '5')
complete('hotspot', ap=True)
assert g['wifi_cache'][1]['ap'] and g['modal'] is g['wifi_cache']
show('stop')
link('c', '6')
complete('c')
assert not g['wifi_cache'][1]['ap'] and g['modal'] is g['wifi_cache']
link('d', '7')
finish(g['share_busy'], ('wifi-error',))
assert g['wifi_cache'] is None and g['modal'] is None
show('show')
g['modal'] = None
complete('d')
assert g['modal'] is None and g['wifi_cache']
link('e', '8')
complete('wrong')
assert not g['wifi_cache'] and not g['share_busy']
print('Wi-Fi QR preload, reuse, invalidation, races and AP transitions OK')
