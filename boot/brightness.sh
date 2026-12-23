#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
set -eu
bl=/sys/class/backlight/pdx215
[ -e "$bl/brightness" ] || exit 1
[ "$#" = 1 ] || exit 2
# Serialise slider and key updates. Closing fd 9 releases even after SIGKILL.
exec 9>/run/pdx-brightness.lock
if command -v flock >/dev/null; then
    flock -x 9
else
    busybox flock -x 9
fi
case "$1" in
    up|down)
        value=$(cat "$bl/actual_brightness") || value=$(cat "$bl/brightness")
        [ "$value" -gt 0 ] || exit 0
        [ "$value" -le 2047 ] || value=2047
        if [ "$1" = up ]; then
            value=$((value + 64))
            [ "$value" -le 2047 ] || value=2047
        else
            [ "$value" -gt 32 ] || exit 0
            value=$((value - 64))
            [ "$value" -ge 32 ] || value=32
        fi ;;
    ''|*[!0-9]*|0*|?????*) exit 2 ;;
    *) value=$1; [ "$value" -le 2047 ] || exit 2 ;;
esac
echo "$value" >"$bl/brightness"
