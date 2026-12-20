#!/usr/bin/env bash
# Compare feature choices while allowing Kconfig's compiler metadata to vary.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
delta=$("$1/scripts/diffconfig" "$here/pdx215.config" "$2")
if [[ -n $delta ]]; then
    printf '%s\n' "$delta"
    if grep -Ev '^ ?(CC_VERSION_TEXT|CLANG_VERSION|AS_VERSION|LLD_VERSION|RUSTC_VERSION|PAHOLE_VERSION) ' <<<"$delta" >&2; then
        echo 'Kernel configuration drift. Review pdx215.config.' >&2
        exit 1
    fi
fi
