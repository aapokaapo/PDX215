# SPDX-License-Identifier: GPL-2.0-only
"""Compare the native framebuffer against Cairo without accessing /dev/fb0."""
from pathlib import Path
import runpy
import sys
import tempfile

import cairo

g = runpy.run_path(str(Path(__file__).resolve().parents[1].joinpath('pdx-dashboard')))['render'].__globals__
stride = 4480
size = stride*2560
def output(lib):
    surface = cairo.ImageSurface.create_for_data(bytearray(size),cairo.FORMAT_RGB24,
                                                 1096,2560,stride)
    return g['Scanout'](surface,stride,lib)

fast = output(str(Path(sys.argv[1]).resolve()))
slow = output('/nonexistent/disabled.so')
assert fast.native and not slow.native
with tempfile.TemporaryFile() as fb:
    for a in (0,90,180,270):
        g['orient'](a)
        w,h = g['W'],g['H']
        assert w*h==548*1280
        src = cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
        c = cairo.Context(src)
        grad = cairo.LinearGradient(0,0,w,h)
        grad.add_color_stop_rgb(0,1,.75,.3)
        grad.add_color_stop_rgb(1,.1,.4,.7)
        c.set_source(grad)
        c.paint()
        fast.paint(fb.fileno(),src)
        assert sum(fast.bands)==80
        slow.blit(src)
        assert fast.buf==slow.buf, a
        assert fast.blit(src)==0 and not any(fast.bands)
        for x,y in [(0,0),(w-1,0),(0,h-1),(w-1,h-1),(w//2,h//2),(16,32)]:
            c.set_source_rgb(1,0,1)
            c.rectangle(x,y,1,1)
            c.fill()
            fast.paint(fb.fileno(),src)
            assert sum(fast.bands)==1
            slow.blit(src)
            fb.seek(0)
            assert fb.read()==slow.buf, (a,x,y)
        print(a,'degrees, full and partial writes match Cairo')
