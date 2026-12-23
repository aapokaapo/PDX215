#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# PDX215. Arguments are a fixed key name and down/up.
# Replace a branch with your command. For example, /bin/pdx-keys toggle
# for assistant:down. Only short tasks here, each runs in its own process.
# Keep brightness in recovery and when no calibrated speaker pair is active.
adjust() {
    if [ -f /run/pdx-speakers/ready ]; then
        set -- "$1" /sys/bus/i2c/drivers/cs35l41/*-004[01]/power/runtime_status
        if [ "$#" = 3 ] && [ "$(cat "$2")" = active ] && [ "$(cat "$3")" = active ]; then
            [ -x /usr/bin/amixer ] || return 1
            # Serialize concurrent key hooks. Never write either codec's raw gain.
            exec 9>/run/pdx-speaker-volume.lock
            /usr/bin/flock -w 1 9 || return 1
            ctl="name=Protected Speaker Playback Volume"
            state=$(/usr/bin/amixer -c XperiaPDX215 cget "$ctl" 2>/dev/null) || return 1
            value=$(printf '%s\n' "$state" | sed -n 's/^  : values=\([0-9][0-9]*\)$/\1/p')
            maximum=$(printf '%s\n' "$state" | sed -n 's/^  ; type=INTEGER,.*min=0,max=\([0-9][0-9]*\),step=[01]$/\1/p')
            [ "$value" -ge 0 ] && [ "$value" -le "$maximum" ] || return 1
            # Older kernels still advertise unity. Never request above -46 dB.
            [ "$maximum" -le 20 ] || maximum=20
            if [ "$value" -gt "$maximum" ]; then
                value=$maximum
            elif [ "$1" = up ]; then
                [ "$value" -lt "$maximum" ] || return 0
                value=$((value+1))
            else
                [ "$value" -gt 0 ] || return 0
                value=$((value-1))
            fi
            /usr/bin/amixer -q -c XperiaPDX215 cset "$ctl" "$value"
            return $?
        fi
    fi
    /bin/pdx-brightness "$1"
}

case "$1:$2" in
    volume-up:down)   adjust up || exit 1 ;;
    volume-down:down) adjust down || exit 1 ;;
    assistant:down)
        /bin/pdx-keys vibrate
        # The Fedora LED client is absent in RAM recovery.
        if [ -x /usr/bin/pdx-led ]; then /usr/bin/pdx-led battery; fi
        ;;
    focus:down)       : ;;
    camera:down)      : ;;
    *:up)             : ;;
    *) exit 1 ;;
esac
echo "PDX043 key=$1 state=$2" >/dev/kmsg
