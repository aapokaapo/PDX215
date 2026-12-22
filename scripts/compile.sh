#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
cd "$(dirname "$0")/.."
bundle=${KERNEL_DIR:-out/linux-sony-pdx215}/out/bundle
dest="$PWD/out/host"
mkdir -p "$dest"
cc=(clang -I. -Iboot --target=aarch64-linux-gnu -nostdlib -nostdinc -static -fuse-ld=lld -Os -fno-stack-protector
    -Wall -Wextra -Werror -Wno-unused-function -isystem "$bundle/nolibc" -isystem "$bundle/include")
"${cc[@]}" -DPDX_SYSTEMD boot/keys.c -o "$dest/pdx-keys"
"${cc[@]}" fedora/device.c -o "$dest/pdx-device"
"${cc[@]}" boot/init.c -o "$dest/init"
clang --target=aarch64-linux-gnu -nostdlib -ffreestanding -fuse-ld=lld -std=c11 -O3 -Wall -Wextra -Werror \
    -fPIC -shared -Wl,-z,relro,-z,now dashboard/dashboard-blit.c -o "$dest/dashboard-blit.so"
(cd installer && CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -buildvcs=false -trimpath -ldflags '-s -w' -o "$dest/installer" .)
