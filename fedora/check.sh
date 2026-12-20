#!/usr/bin/bash
set -euo pipefail
trap 'echo "Guest failure on line $LINENO, status $?" > /dev/ttyAMA0' ERR
exec >/dev/ttyAMA0 2>&1
echo "Starting VM checks"
systemctl is-active --quiet cockpit.socket
systemctl is-enabled --quiet getty@tty1.service
test "$(systemctl show -p User --value getty@tty1.service)" = dashboard
test "$(id -u dashboard)" = 1000
id -nG admin | grep -qw wheel
if id -nG dashboard | grep -qw wheel; then exit 1; fi
rpm -q cockpit cockpit-system
curl --fail --silent --show-error --retry 5 --retry-connrefused --insecure https://127.0.0.1:9090/ping | grep -i cockpit
runuser -u dashboard -- python3 -B - <<'PY'
import runpy
g=runpy.run_path('/usr/local/bin/pdx-dashboard')['render'].__globals__
g['last_poll']=float('inf')
g['sample']()
assert len(g['languages']) == 10
for angle in (0,90):
    g['orient'](angle)
    for page in range(len(g['tabs'])):
        g['render'](view=page)
PY
echo XPERIA_CHECK_OK >/dev/ttyAMA0
