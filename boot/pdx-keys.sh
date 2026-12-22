#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# PDX215. Arguments are a fixed key name and down/up.
# Replace a branch with your command. For example, /bin/pdx-keys toggle
# for assistant:down. Only short tasks here, each runs in its own process.
case "$1:$2" in
    volume-up:down)   /bin/pdx-brightness up ;;
    volume-down:down) /bin/pdx-brightness down ;;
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
