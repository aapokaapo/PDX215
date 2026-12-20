#!/usr/bin/env bash
# Validate the actual compiled DTB against the upstream and local schemas.
set -euo pipefail
cd "$(dirname "$0")/.."
scripts=${LINUX_SRC:-linux-next}
bindings=Documentation/devicetree/bindings
stage=$(mktemp -d out/bindings.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
cp -a "$scripts/$bindings" "$stage/tree"
cp kernel/bindings/sony,*.yaml "$stage/tree/display/panel/"
cp kernel/bindings/cirrus,*.yaml "$stage/tree/input/"
# kernel/build.sh restores the source tree after compilation.
target=media/qcom,sm8250-venus.yaml
if ! grep -q '^  non-pixel:' "$stage/tree/$target"; then
    mkdir -p "$stage/$bindings/media"
    cp "$stage/tree/$target" "$stage/$bindings/$target"
    git apply --include="$stage/$bindings/$target" --directory="$stage" kernel/patches/venus.patch
    mv "$stage/$bindings/$target" "$stage/tree/$target"
    grep -q "^  non-pixel:" "$stage/tree/$target"
fi
dt-doc-validate "$stage/tree/$target"
dt-mk-schema -j "$stage/tree" > "$stage/schema.json"
dt-validate -s "$stage/schema.json" out/standalone/pdx215.dtb >"$stage/check.log" 2>&1
cat "$stage/check.log"
test ! -s "$stage/check.log"
