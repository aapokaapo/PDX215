#!/usr/bin/env bash
# Fetch into private staging directories. Never reset an existing checkout.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(dirname "$here")
pin=$(cat "$here/linux-next.commit")
[[ $pin =~ ^[0-9a-f]{40}$ ]]
src=$(realpath -m "${LINUX_SRC:-$root/linux-next}")
upstream=https://git.kernel.org/pub/scm/linux/kernel/git/next/linux-next.git
stage=
cleanup() { if [[ -n $stage ]]; then rm -rf -- "$stage"; fi; }
trap cleanup EXIT

linux_source() {
    if [[ ! -e $src ]]; then
        mkdir -p "$(dirname "$src")"
        stage=$(mktemp -d "$src.fetch.XXXXXXXX")
        git -C "$stage" init --quiet
        git -C "$stage" remote add origin "$upstream"
        # Select the advertised tag from the pinned commit, including peeled tags.
        local ref
        ref=$(git -C "$stage" ls-remote --tags origin 'refs/tags/next-*' |
            awk -v pin="$pin" '$1 == pin {sub(/\^\{\}$/, "", $2); print $2}' |
            LC_ALL=C sort | head -n 1)
        [[ $ref =~ ^refs/tags/next-[0-9]{8}$ ]] ||
            { echo "No linux-next tag for $pin. Provide a clean LINUX_SRC checkout." >&2; exit 1; }
        git -C "$stage" fetch --no-tags --depth=1 origin "$ref"
        [[ $(git -C "$stage" rev-parse 'FETCH_HEAD^{commit}') == "$pin" ]] ||
            { echo 'Unexpected linux-next tag' >&2; exit 1; }
        git -C "$stage" checkout --quiet --detach "$pin"
        mv -T "$stage" "$src"
        stage=
    fi
    [[ -e $src/.git && $(git -C "$src" rev-parse HEAD) == "$pin" &&
       -z $(git -C "$src" status --porcelain) ]] ||
        { echo "Expected clean $pin at $src" >&2; exit 1; }
    echo "linux-next $pin"
}

sony_sources() {
    local group=$1 base=$root/out/sources repo rev name digest target
    mkdir -p "$base"
    stage=$(mktemp -d "$base/.download.XXXXXXXX")
    while read -r digest repo rev name; do
        [[ $digest =~ ^[0-9a-f]{64}$ && $rev =~ ^[0-9a-f]{40}$ ]]
        [[ $repo =~ ^kernel(-copyleft|-copyleft-dts|-techpack-video)?$ ]]
        [[ $name =~ ^[a-zA-Z0-9_/-]+\.[a-z]+$ ]]
        target=$base/$repo/$name
        if [[ ! -e $target ]]; then
            curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
                --max-time 120 --retry 3 --output "$stage/file" \
                "https://raw.githubusercontent.com/sonyxperiadev/$repo/$rev/$name"
            echo "$digest  $stage/file" | sha256sum --quiet -c -
            mkdir -p "$(dirname "$target")"
            mv -T "$stage/file" "$target"
        fi
        echo "$digest  $target" | sha256sum -c -
    done < "$here/$group.sources"
    rmdir "$stage"
    stage=
}

case "${1:-linux}" in
    linux) linux_source ;;
    modules) sony_sources modules ;;
    all) linux_source; sony_sources modules ;;
    *) echo 'Usage: kernel/fetch.sh [linux|modules|all]' >&2; exit 2 ;;
esac
