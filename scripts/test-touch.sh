#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Run on a booted PDX215 over SSH. Never instantiate an unknown I2C client.
set -euo pipefail
[[ $EUID == 0 && $# == 0 ]] || { echo "Run as root, without arguments" >&2; exit 1; }
grep -Fzxq sony,pdx215-generic /sys/firmware/devicetree/base/compatible
adapter=$(realpath -e /dev/pdxtouch)
[[ $adapter =~ ^/dev/i2c-([0-9]+)$ && -c $adapter ]]
number=${BASH_REMATCH[1]}
bus=/sys/bus/platform/devices/990000.i2c/i2c-$number
client=$bus/$number-0048
[[ -d $bus && ! -e $client && -w $bus/new_device && -w $bus/delete_device ]]
[[ $(realpath "$bus/of_node") == /sys/firmware/devicetree/base/soc@0/geniqup@9c0000/i2c@990000 ]]
systemctl is-active --quiet pdx-touch.service
created=0
restore() {
    if (( created )) && [[ -e $client && $(<"$client/name") == sec-ac3792 ]]; then
        echo 0x48 > "$bus/delete_device"
    fi
    if [[ ! -e $client ]]; then
        systemctl start pdx-touch.service
    fi
}
trap restore EXIT
trap 'exit 1' INT TERM HUP
systemctl stop pdx-touch.service
echo 'sec-ac3792 0x48' > "$bus/new_device"
created=1
[[ -L $client/driver ]] || { echo 'Driver did not bind' >&2; exit 1; }
grep -Fxq 'Samsung AC3792' "$client"/input/input*/name
echo 'Try the touchscreen now. Restoring FIFO input in 60 seconds.'
sleep 60
