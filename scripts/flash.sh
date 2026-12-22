#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Manual-only. The normal build and USB installer never call fastboot.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# == 1 || ( $# == 2 && $2 == --write ) ]] || { echo "Usage: $0 SERIAL [--write]" >&2; exit 2; }
serial=$1
[[ $serial =~ ^[[:alnum:]_.-]+$ && $serial != -* ]]
exec 9>out/fedora.lock
flock -n 9
cmp boot/kernel.commit out/phone/source.commit
(cd out/phone && sha256sum --quiet -c SHA256SUMS boot.img.sha256)
image=out/phone/boot.img
bytes=$(stat -c %s "$image")
(( bytes > 4096 && bytes <= 0x6000000 ))
[[ $(head -c 8 "$image") == ANDROID! ]]
check() {
    local value
    value=$(fastboot -s "$serial" getvar "$1" 2>&1)
    if ! grep -Eq "^$1:[[:space:]]+$2[[:space:]]*$" <<<"$value"; then
        echo "Unexpected fastboot result for $1" >&2
        exit 1
    fi
}
device() {
    [[ $(fastboot devices | awk '$2=="fastboot"{print $1}') == "$serial" ]]
    check product XQ-BC52
    check unlocked yes
    check current-slot a
    check slot-retry-count:a '[1-7]'
    check slot-unbootable:a no
    check slot-successful:b yes
    check slot-unbootable:b no
    check partition-size:boot_a '0x0*6000000'
}
device
printf 'Verified %s for %s, boot_a, %s bytes, Fedora target %s\n' "$image" "$serial" "$bytes" "$(cat out/phone/target)"
[[ ${2:-} == --write ]] || exit 0
python3 -B -c 'from boot.package import recovery; recovery()'
read -r -p "Type FLASH $serial boot_a to overwrite this partition: " reply
[[ $reply == "FLASH $serial boot_a" ]]
(cd out/phone && sha256sum --quiet -c boot.img.sha256)
device
fastboot -s "$serial" flash boot_a "$image"
