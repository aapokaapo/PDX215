#!/usr/bin/env python3
"""Check resolved connector graph, including both ends of each physical link."""
import subprocess
from pathlib import Path
import re

dt = Path('out/standalone/pdx215.dtb')
def get(node,key):
    return subprocess.check_output(['fdtget','-tx',dt,node,key],text=True).strip()

def props(node):
    return subprocess.check_output(['fdtget','-p',dt,node],text=True).splitlines()

usb = '/soc@0/usb@a600000'
phy = '/soc@0/phy@88e8000'
pmic = '/pmic-glink'
port = pmic + '/connector@0'
tlmm = '/soc@0/pinctrl@f100000'
if get(pmic,'orientation-gpios').split() != [get(tlmm,'phandle'),'51','0']:
    raise ValueError('expected TLMM 81 active high')
if 'orientation-switch' not in props(phy):
    raise ValueError('unexpected GPIO override or missing PHY switch')
if 'usb-role-switch' not in props(usb):
    raise ValueError('missing role switch')
if any('maximum-speed' in props(node) for node in (usb,phy,port)):
    raise ValueError('expected controller speed defaults')
for a,b in [(usb+'0',port+'0'),(usb+'1',phy+'1'),(phy+'0',port+'1')]:
    a,b = (x[:-1]+'/ports/port@'+x[-1]+'/endpoint' for x in (a,b))
    if get(a,'phandle') != get(b,'remote-endpoint') or get(b,'phandle') != get(a,'remote-endpoint'):
        raise ValueError((a,b))
    print(a,'<->',b)
