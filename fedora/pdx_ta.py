# SPDX-License-Identifier: GPL-2.0-only
"""Read only named factory calibration fields for the verified PDX215 layout."""
import fcntl
import os
from pathlib import Path
import stat
import struct

MAGIC = 0x3bf8e9c1
BLOCK = 1 << 20
CAL_UNITS = {"L": (4703, 4704, 4705), "R": (4709, 4710, 4711)}
CAL_FIELDS = ("CAL_R", "CAL_STATUS", "CAL_CHECKSUM")
SIZES = {
    "speakers": {u: 4 for ids in CAL_UNITS.values() for u in ids},
}


def require(ok, reason="Invalid TA structure"):
    if not ok:
        raise RuntimeError(reason)


def index_units(read, sizes):
    """Scan record headers. Neither read nor return unrelated payloads."""
    index = {}
    for base in (0, BLOCK):
        require(read(4, base) == struct.pack('<I', MAGIC))
        pos = base + 12
        limit = base + BLOCK
        while pos + 16 <= limit:
            header = read(16, pos)
            require(len(header) == 16)
            unit, size, magic, _ = struct.unpack('<4I', header)
            if magic != MAGIC:
                break
            pos += 16
            require(size <= limit - pos)
            if unit in sizes:
                require(size == sizes[unit] and unit not in index)
                index[unit] = (pos, size)
            pos += (size + 3) & ~3
    require(index.keys() == sizes.keys(), "Missing TA field")
    return index


def require_ram_swap():
    """Allow no swap or the verified RAM-only Fedora zram device."""
    try:
        lines = Path('/proc/swaps').read_text().splitlines()
    except FileNotFoundError:
        # Older development kernels were built without CONFIG_SWAP.
        require(Path('/proc/self/status').is_file(), "Missing procfs")
        return
    require(lines and lines[0].split() == ['Filename', 'Type', 'Size', 'Used', 'Priority'],
            "Invalid swap list")
    if len(lines) == 1:
        return
    fields = lines[1].split()
    require(len(lines) == 2 and len(fields) == 5 and fields[:2] == ['/dev/zram0', 'partition'],
            "Persistent or unrecognized swap enabled")
    node = Path('/dev/zram0').lstat()
    require(stat.S_ISBLK(node.st_mode), "Unexpected zram device")
    device = Path('/sys/dev/block', f'{os.major(node.st_rdev)}:{os.minor(node.st_rdev)}')
    expected = Path('/sys/devices/virtual/block/zram0')
    require(device.resolve(strict=True) == expected, "Swap device is not zram0")
    try:
        backing = (expected / 'backing_dev').read_text().strip()
    except FileNotFoundError:
        # CONFIG_ZRAM_WRITEBACK=n on the pinned build.
        require((expected / 'disksize').is_file(), "Missing zram attributes")
        return
    require(backing == 'none', "zram writeback enabled")


def internal_ta(sys):
    # The partition GUID belongs to the individual handset. Match the
    # non-removable SM8350 UFS controller and LUN 0, even with USB attached.
    path = sys.resolve(strict=True)
    require(path.is_relative_to('/sys/devices/platform/soc@0/1d84000.ufshc')
            and path.parents[1].name == 'block'
            and path.parents[2].name.endswith(':0:0:0')
            and (path.parent/'removable').read_text().strip() == '0'
            and (path.parent/'queue/logical_block_size').read_text().strip() == '4096'
            and (path/'partition').read_text().strip() == '1', 'Unexpected TA device')


def partition():
    require(b'sony,pdx215-generic' in Path('/proc/device-tree/compatible').read_bytes().split(b'\0'),
            "Wrong board")
    require_ram_swap()
    node = Path('/dev/disk/by-partlabel/TA').resolve(strict=True)
    sys = Path('/sys/class/block', node.name)
    internal_ta(sys)
    attrs = dict(line.split('=', 1) for line in (sys/'uevent').read_text().splitlines())
    require(attrs['PARTNAME'] == 'TA' and attrs['DEVTYPE'] == 'partition' and attrs['DEVNAME'] == node.name
            and int((sys/'start').read_text()) == 48 and int((sys/'size').read_text()) == 16384
            and (sys/'ro').read_text().strip() == '1' and not any((sys/'holders').iterdir()),
            "TA identity or protection mismatch")
    dev = (sys/'dev').read_text().strip()
    require(not any(line.split()[2] == dev for line in Path('/proc/self/mountinfo').read_text().splitlines()),
            "TA is mounted")
    return node, os.makedev(*map(int, dev.split(':')))


def read_factory(group):
    sizes = SIZES[group]
    node, dev = partition()
    fd = os.open(node, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        require(stat.S_ISBLK(st.st_mode) and st.st_rdev == dev and
                os.lseek(fd, 0, os.SEEK_END) == 8388608)
        # BLKROGET queries the opened partition. Never change its protection.
        require(fcntl.ioctl(fd, 0x125e, bytes(4)) == struct.pack('=i', 1), "TA writable")
        index = index_units(lambda n, pos: os.pread(fd, n, pos), sizes)
        fields = {unit: os.pread(fd, size, pos) for unit, (pos, size) in index.items()}
        require(all(len(fields[u]) == size for u, size in sizes.items()), "Short TA read")
        require(partition() == (node, dev))
        return fields
    finally:
        os.close(fd)


def calibration_words(fields):
    """Validate an isolated stereo pair in memory. Never open TA or write controls."""
    if set(fields) != set(CAL_UNITS["L"] + CAL_UNITS["R"]):
        raise ValueError("Expected exactly six speaker fields")
    result = {}
    for side, units in CAL_UNITS.items():
        raw = [fields[unit] for unit in units]
        if any(type(word) is not bytes or len(word) != 4 for word in raw):
            raise ValueError(f"Invalid {side} calibration word")
        # Sony reverses the unit bytes for the DSP. Check the original checksum
        # against the pinned cs-amp-lib convention rather than generating one.
        resistance, status, checksum = (int.from_bytes(word, "little") for word in raw)
        if not (0 < resistance <= 0xffff and status == 1 and checksum == resistance + 1):
            raise ValueError(f"Inconsistent {side} calibration")
        result[side] = dict(zip(CAL_FIELDS, (word[::-1] for word in raw), strict=True))
    return result
