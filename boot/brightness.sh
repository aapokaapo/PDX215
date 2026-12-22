#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
set -eu
bl=/sys/class/backlight/pdx215
[ -e "$bl/brightness" ] || exit 1
[ "$#" = 1 ] || exit 2
case "$1" in
    up|down)
        mkdir /run/pdx-brightness || exit 1
        trap 'if command -v busybox >/dev/null; then busybox rmdir /run/pdx-brightness; else rmdir /run/pdx-brightness; fi' EXIT
        value=$(cat "$bl/actual_brightness") || value=$(cat "$bl/brightness")
        [ "$value" -gt 0 ] || exit 0
        if [ "$1" = up ]; then
            value=$((value + 128))
            [ "$value" -le 4095 ] || value=4095
        else
            [ "$value" -gt 32 ] || exit 0
            value=$((value - 128))
            [ "$value" -ge 32 ] || value=32
        fi ;;
    ''|*[!0-9]*|0*|?????*) exit 2 ;;
    *) value=$1; [ "$value" -le 4095 ] || exit 2 ;;
esac
echo "$value" >"$bl/brightness"
