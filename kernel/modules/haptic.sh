#!/usr/bin/env bash
# Prepare the Sony a5e4c8edf6ad6b90bad0029c8dba7b25b96ccbdd sources for Kbuild.
set -euo pipefail
m=../out/standalone/build/pdx-modules
inputs=../out/sources/kernel-copyleft/kernel-modules/cs40l25
mkdir -p "$m/include/linux/"{mfd,platform_data}
cp "$inputs"/drivers/misc/cs40l2x{,-tables}.c "$m/"
for sub in mfd platform_data; do
    cp "$inputs/include/linux/$sub/cs40l2x.h" "$m/include/linux/$sub/"
done
patch=$PWD/modules/cs40l2x.diff
git patch-id --stable < "$patch"
cd "$m"
# Apply only to the copied sources, including when nested in a project checkout.
export GIT_CEILING_DIRECTORIES=$(dirname "$PWD")
git apply --check "$patch"
if git apply --reverse --check "$patch" 2>/dev/null; then exit 1; fi
git apply "$patch"
