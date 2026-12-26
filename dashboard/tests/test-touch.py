# SPDX-License-Identifier: GPL-2.0-only
"""Replay Samsung FIFO frames without accessing hardware."""
import os
import runpy
from tempfile import TemporaryDirectory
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


def reject(controller, number):
    try:
        app['verify_adapter'](controller, os.makedev(89, number))
    except SystemExit:
        return
    raise AssertionError('unsafe adapter accepted')


for number in (3, 4, 12):
    with TemporaryDirectory() as tmp:
        controller = Path(tmp)/'990000.i2c'
        reject(controller, number)
        bus = controller/f'i2c-{number}'
        node = bus/'i2c-dev'/bus.name
        node.mkdir(parents=True)
        (node/'dev').write_text(f'89:{number}\n')
        app['verify_adapter'](controller, os.makedev(89, number))
        reject(controller, 0)
        client = bus/f'{number}-0048'
        client.mkdir()
        reject(controller, number)
        client.rmdir()
        (controller/'i2c-0').mkdir()
        reject(controller, number)
print('Touch adapter identity and ownership OK')
