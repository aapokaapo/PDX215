"""Read-only import from one authorized Android device or verified local files."""
import os
from pathlib import Path
import subprocess as sp
from fedora.build import bundle, verify_firmware

def main():
    directory = Path(os.getenv('FIRMWARE') or bundle/'lib/firmware')
    if not os.getenv('FIRMWARE') and not (bundle/'SHA256SUMS').exists():
        cmd=['python3','-B','kernel/phone.py','--adb','--firmware']
        if os.getenv('SERIAL'):
            cmd.extend(['--serial',os.environ['SERIAL']])
        sp.run(cmd,check=True)
    print('Verified firmware files:',len(verify_firmware(directory)))

if __name__=='__main__':
    main()
