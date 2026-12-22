# SPDX-License-Identifier: GPL-2.0-only
"""Replay Samsung FIFO frames without accessing hardware."""
import runpy
from pathlib import Path

app = runpy.run_path(str(Path(__file__).resolve().parents[1].joinpath('pdx-touch')))
decode = app['decode']
assert decode(bytes.fromhex('090010000000003f')) is None
assert decode(bytes.fromhex('440a8afb0b0a253f')) == (1,175,2219)
assert decode(bytes.fromhex('c4525dd600000000')) == (3,1325,1494)
assert decode(bytes.fromhex('44ffffff00000000')) is None
frames = [(0x60,8,bytes.fromhex('440a8afb0b0a253f')),
          (0x61,504,bytes.fromhex('840a8afb0b0a2501')*63),
          (0x61,8,bytes.fromhex('c4525dd600000000'))]


def read(reg, n):
    cmd, length, data = frames.pop(0)
    assert (reg,n) == (cmd,length)
    return data


app['events'].__globals__['read'] = read
assert len(list(app['events']())) == 65 and not frames
print('Samsung coordinate and FIFO replay OK')
