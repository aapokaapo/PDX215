# SPDX-License-Identifier: GPL-2.0-only
"""Host-side Sony boot envelope. Never select a slot or issue a device command."""
from pathlib import Path
import configparser
import gzip
import os
import struct
import subprocess as sp
import tempfile
import tarfile
import hashlib

from fedora.build import build, dest, digest, selected_target

layout = configparser.ConfigParser(interpolation=None)
layout.read(Path(__file__).with_name('bootimg.conf'))
HEADER, PAGE, BASE, KERNEL, OFFSET, TAGS, CAPACITY = (
    int(layout['boot'][key], 0) for key in
    ('header_version','page_size','base','kernel_offset','ramdisk_offset','tags_offset','capacity'))
if (HEADER,PAGE,BASE,KERNEL,OFFSET,TAGS,CAPACITY) != (1,4096,0,0x8000,0x4000000,0x100,0x6000000):
    raise ValueError('Unverified XQ-BC52 image layout')
STOCK = 'cfcdb904e217edf814dd37547ed43767bf67471bfeca7f15f0b1af2b5d2d78bf'
CMD = Path(__file__).with_name('cmdline').read_text(encoding='ascii').strip()
if len(CMD) >= 512 or '\n' in CMD or 'rdinit=/init' not in CMD.split():
    raise ValueError('Invalid early userspace command line')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify_stock(stock):
    require(stock.is_file(), 'Supply a matching stock boot image or Sony boot SIN. See docs/install.md.')
    if stock.suffix.lower()=='.sin':
        require(digest(stock)=='07d1247d03b55d77939344782ce4e79e10c331518cf1e86837c31cacd0efae8e',
                'Unexpected stock SIN')
        with tarfile.open(stock,'r:') as archive:
            part=archive.getmember('boot.000')
            require(part.isfile() and part.size==CAPACITY,'Unexpected stock boot size')
            data=archive.extractfile(part).read()
    else:
        require(stock.stat().st_size==CAPACITY,'Unexpected stock boot size')
        data=stock.read_bytes()
    require(hashlib.sha256(data).hexdigest()==STOCK,'Incorrect stock boot image')
    header=data[:44]
    require(header[:8]==b'ANDROID!' and struct.unpack_from('<I',header,40)==(3,),
            'Invalid stock header')


def recovery():
    stock=Path(os.getenv('RECOVERY_BOOT') or 'stock/boot.img')
    if not os.getenv('RECOVERY_BOOT') and not stock.exists():
        found=list(Path('stock').rglob('boot_*.sin'))
        require(len(found)==1,'Supply exactly one matching stock/boot_*.sin or stock/boot.img')
        stock=found[0]
    verify_stock(stock)
    print('Check your own XQ-BC52, boot_a capacity (0x6000000), supported boot '
          'layout and tested recovery route. Packaging does not unlock or flash anything.')
    require(input('Type RECOVERY READY after these checks: ').strip()=='RECOVERY READY',
            'Recovery not confirmed. Keeping the separate files only.')


def validate_layout(raw,kernel,dtb,ram):
    require(gzip.decompress(kernel)==raw,'kernel compression')
    require(dtb[:8]==struct.pack('>II',0xd00dfeed,len(dtb)),'bad DTB')
    require(KERNEL+max(len(raw),len(kernel))+len(dtb)<=OFFSET,'load range overlap')
    size=PAGE+sum((n+PAGE-1)//PAGE*PAGE for n in (len(kernel)+len(dtb),len(ram)))
    require(size<=CAPACITY,'boot partition too small')
    return size


def package():
    os.umask(0o077)
    sp.run(['sha256sum','-c','SHA256SUMS'],cwd=dest,check=True)
    target = selected_target()
    require((dest/'target').read_text() == target+'\n', 'installation target mismatch')
    print('Selected Fedora root:',target)
    sp.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=build,check=True)
    require((dest/'source.commit').read_bytes()==Path('boot/kernel.commit').read_bytes(),
            'source revision mismatch')
    require(digest(dest/'pdx215.dtb')==digest(build/'pdx215.dtb') and
            digest(dest/'Image')==digest(build/'Image'),'different build')
    sp.run(['scripts/fetch-kernel.sh','bindings'],check=True)
    raw,compressed,dtb,ram=[(dest/name).read_bytes() for name in
                            ('Image','Image.gz','pdx215.dtb','initramfs.cpio.gz')]
    size=validate_layout(raw,compressed,dtb,ram)
    recovery()
    with tempfile.TemporaryDirectory(dir=dest) as folder:
        tmp=Path(folder)
        joined=tmp/'kernel-dtb'
        joined.write_bytes(compressed+dtb)
        image=tmp/'boot.img'
        sp.run(['mkbootimg','--header_version',str(HEADER),'--base',str(BASE),'--pagesize',str(PAGE),
                '--kernel_offset',hex(KERNEL),'--ramdisk_offset',hex(OFFSET),'--tags_offset',hex(TAGS),
                '--kernel',joined,'--ramdisk',dest/'initramfs.cpio.gz','--cmdline',CMD,'-o',image],check=True)
        data=image.read_bytes()
        require(len(data)==size and data[:8]==b'ANDROID!', 'boot image size or magic')
        require(struct.unpack_from('<10I',data,8)==
                (len(compressed)+len(dtb),KERNEL,len(ram),OFFSET,0,0,TAGS,PAGE,HEADER,0),'header fields')
        require(struct.unpack_from('<IQI',data,1632)==(0,0,1648),'header extension')
        require(data[64:576].rstrip(b'\0')==CMD.encode() and not any(data[608:1632]),'command line')
        sp.run(['unpack_bootimg','--boot_img',image,'--out',tmp],check=True,stdout=sp.DEVNULL)
        require((tmp/'kernel').read_bytes()==compressed+dtb and
                (tmp/'ramdisk').read_bytes()==ram,'boot payload mismatch')
        checksum=digest(image)
        image.replace(dest/'boot.img')
        (dest/'boot.img.sha256').write_text(checksum+'  boot.img\n')
        print('Verified out/phone/boot.img',checksum)


if __name__=='__main__':
    package()
