#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
tree=out/standalone/src
dest="$PWD/out/host"
mkdir -p "$dest"
make -s -C "$tree" ARCH=arm64 LLVM=1 -j4 O="$dest/uapi" INSTALL_HDR_PATH="$dest/sysroot" headers_install
cc=(clang -I. -Iboot --target=aarch64-linux-gnu -nostdlib -nostdinc -static -fuse-ld=lld -Os -fno-stack-protector
    -Wall -Wextra -Werror -Wno-unused-function -isystem "$tree/tools/include/nolibc" -isystem "$dest/sysroot/include")
"${cc[@]}" -DPDX_SYSTEMD boot/keys.c -o "$dest/pdx-keys"
"${cc[@]}" fedora/device.c -o "$dest/pdx-device"
"${cc[@]}" boot/init.c -o "$dest/init"
clang --target=aarch64-linux-gnu -nostdlib -ffreestanding -fuse-ld=lld -std=c11 -O3 -Wall -Wextra -Werror \
    -fPIC -shared -Wl,-z,relro,-z,now fedora/dashboard-blit.c -o "$dest/dashboard-blit.so"
(cd installer && CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -buildvcs=false -trimpath -ldflags '-s -w' -o "$dest/installer" .)
