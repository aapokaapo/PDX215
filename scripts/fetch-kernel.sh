#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Resolve the board repository independently of its pinned Linux source.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
pin=$(cat boot/kernel.commit)
[[ $pin =~ ^[0-9a-f]{40}$ ]]
repo=${KERNEL_REPO:-https://github.com/aapokaapo/linux-sony-pdx215.git}
dir=${KERNEL_DIR:-out/linux-sony-pdx215}
if [[ ! -e $dir && -z ${KERNEL_DIR:-} ]]; then
    mkdir -p out
    stage=$(mktemp -d out/.kernel.XXXXXXXX)
    trap 'rm -rf -- "$stage"' EXIT
    git init -q "$stage"
    git -C "$stage" remote add origin "$repo"
    git -C "$stage" fetch --no-tags --depth=1 origin "$pin"
    git -C "$stage" checkout -q --detach "$pin"
    mv -T "$stage" "$dir"
    trap - EXIT
fi
if [[ ! -d $dir || ! -e $dir/.git || $(git -C "$dir" rev-parse HEAD) != "$pin" ||
      -n $(git -C "$dir" status --porcelain) ]]; then
    echo "Expected clean linux-sony-pdx215 at $pin in $dir. Move an old checkout aside or set KERNEL_DIR." >&2
    exit 1
fi
if [[ -n ${LINUX_SRC:-} ]]; then
    LINUX_SRC=$(realpath "$LINUX_SRC")
    export LINUX_SRC
elif [[ -d linux-next/.git ]]; then
    export LINUX_SRC=$(realpath linux-next)
fi
case ${1:-fetch} in
    fetch) echo "linux-sony-pdx215 $pin" ;;
    check|kernel|bundle|bindings) exec make -C "$dir" "$1" ;;
    *) echo "Usage: $0 [fetch|check|kernel|bundle|bindings]" >&2; exit 2 ;;
esac
