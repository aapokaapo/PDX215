#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Extract only the signed Fedora Minimal root partition, without mounting it.
set -euo pipefail
umask 077
cd "$(dirname "$(realpath "$0")")/.."
mkdir -p out/fedora
cd out/fedora
url=https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Spins/aarch64/images
name=Fedora-Minimal-45-1.4.aarch64.raw.xz
key=/usr/share/distribution-gpg-keys/fedora/RPM-GPG-KEY-fedora-45-primary
test -r "$key"
tmp=$(mktemp -d ./prepare.XXXXXXXX)
trap 'rm -f "$tmp"/{key.gpg,CHECKSUM,download,raw,root.ext4}; rmdir "$tmp"' EXIT
gpg --batch --dearmor <"$key" >"$tmp/key.gpg"
if [[ ! -f CHECKSUM ]]; then
    curl -fsSL --proto '=https' --proto-redir '=https' "$url/Fedora-Spins-45-1.4-aarch64-CHECKSUM" -o "$tmp/CHECKSUM"
    mv "$tmp/CHECKSUM" CHECKSUM
fi
gpgv --keyring "$PWD/$tmp/key.gpg" CHECKSUM
hash=85cd74fc507b42e0bdb3921f9a4396ba231596de49733492d4f4fc86a45d3841
grep -Fx "SHA256 ($name) = $hash" CHECKSUM
if [[ ! -f minimal.raw.xz ]]; then
    curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 "$url/$name" -o "$tmp/download"
    echo "$hash  $tmp/download" | sha256sum -c -
    mv "$tmp/download" minimal.raw.xz
fi
echo "$hash  minimal.raw.xz" | sha256sum -c -
if [[ ! -f root.ext4 ]]; then
    xz -dc minimal.raw.xz >"$tmp/raw"
    # Exact layout of the hash-pinned image. 4638720 sectors of 512 bytes.
    dd if="$tmp/raw" of="$tmp/root.ext4" bs=1M skip=2265 count=3072 conv=sparse status=none
    test "$(blkid -p -s TYPE -o value "$tmp/root.ext4")" = ext4
    e2fsck -fn "$tmp/root.ext4"
    mv "$tmp/root.ext4" root.ext4
fi
echo '8b7af92fee8b721c18dc8838d023ab5a98f09ea4d19662618dec9698585b5f22  root.ext4' | sha256sum -c -
