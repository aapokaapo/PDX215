#!/bin/bash
# Called from kernel/build.sh with the complete patch series still applied.
set -euo pipefail
umask 077
src=$(realpath ../out/standalone/src)
k=$(realpath ../out/standalone/build)
dt=$k/enable.dtbo
dtc -I dts -O dtb modules/enable.dts -o "$dt"
inputs=(modules.sources modules/enable.dts)
m=$k/pdx-modules
test "$(git -C "$src" rev-parse HEAD)" = "$(cat linux-next.commit)"
git -C "$src" apply --reverse --check "$PWD"/patches/*.patch
grep -qx CONFIG_REGULATOR_QCOM_REFGEN=m "$k/.config"
grep -qx CONFIG_MODULE_SIG_FORCE=y "$k/.config"
grep -qx CONFIG_MODULE_SIG_SHA256=y "$k/.config"
bash modules/haptic.sh
cp modules/{pdx-display-boot.c,refgen.h} "$m/"
echo "103bd3e30a2fd733297b577e94044c3cc15d36268b92bed4893162fa12ef2bd3  $dt" | sha256sum -c -
python3 - "$m/enable.h" "$dt" <<'PY'
from pathlib import Path
import json, subprocess, sys
dt = Path(sys.argv[2])
paths = [subprocess.check_output(['fdtget', '-t', 's', dt, f'/fragment@{i}', 'target-path'],
                                 text=True).strip() for i in range(7)]
assert len(set(paths)) == 7
with open(sys.argv[1], 'w') as f:
    print('#define DISPCC_INDEX', paths.index('/soc@0/clock-controller@af00000'), file=f)
    print('static const char * const paths[] = {', file=f)
    for path in paths:
        print('\t' + json.dumps(path) + ',', file=f)
    print('};', file=f)
    print('static const unsigned char overlay[] = {' + ','.join(map(str, dt.read_bytes())) + '};', file=f)
PY
cat >"$m/Makefile" <<'MAKE'
obj-m := pdx-display-boot.o cirrus_cs40l2x.o
cirrus_cs40l2x-y := cs40l2x.o cs40l2x-tables.o
ccflags-y += -I$(src)/include
MAKE
build=(make -s -C "$src" ARCH=arm64 LLVM=1 O="$k")
"${build[@]}" drivers/regulator/qcom-refgen-regulator.ko
# External modules use only built-in symbols, never an old modules tree.
cp "$k/vmlinux.symvers" "$k/Module.symvers"
"${build[@]}" M="$m" modules
cp "$k/drivers/regulator/qcom-refgen-regulator.ko" "$m/"
chmod 600 "$k/certs/signing_key.pem"
mkdir -p "$k/signed"
for name in pdx-display-boot qcom-refgen-regulator cirrus_cs40l2x; do
    ko="$k/signed/$name.ko"
    test "$(modinfo -F vermagic "$m/$name.ko" | cut -d' ' -f1)" = "$(cat "$k/include/config/kernel.release")"
    test -z "$(modinfo -F depends "$m/$name.ko")"
    nm -u "$m/$name.ko" | awk '{print $NF}' | sort -u >"$m/$name.undefined"
    cut -f2 "$k/vmlinux.symvers" | sort -u >"$m/builtin.symbols"
    comm -23 "$m/$name.undefined" "$m/builtin.symbols" | cmp - /dev/null
    "$k/scripts/sign-file" sha256 "$k/certs/signing_key.pem" "$k/certs/signing_key.x509" "$m/$name.ko" "$ko"
    test "$(modinfo -F sig_hashalgo "$ko")" = sha256
done
sha256sum modules/{*.sh,*.c,*.h,*.diff} "${inputs[@]}" \
    "$k"/{vmlinux.symvers,certs/signing_key.x509,signed/*.ko,arch/arm64/boot/Image.gz} >"$k/modules.sha256"
