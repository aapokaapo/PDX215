#!/usr/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# VM-only customization. The host stages a verified tar archive on the disposable root.
set -euo pipefail
trap 'echo "Guest failure on line $LINENO, status $?" > /dev/ttyAMA0' ERR
exec >/dev/ttyAMA0 2>&1
export LC_ALL=C.UTF-8
test "$(uname -m)" = aarch64
test "$(findmnt -no SOURCE /)" = /dev/vda
test "$(cat /sys/block/vda/serial)" = xperia-build
work=$(mktemp -d /run/pdx.XXXXXXXX)
cd "$work"
python3 -I -c "import tarfile; tarfile.open('/xperia-files.tar', mode='r|').extractall(filter='data')"
rpm -q zram-generator-defaults systemd-oomd-defaults cryptsetup bluez atheros-firmware cockpit cockpit-system NetworkManager-wifi podman NetworkManager-wwan ModemManager mobile-broadband-provider-info libqmi-utils openssh-server openssh-clients
rpm -q alsa-utils alsa-ucm alsa-ucm-utils pipewire pipewire-alsa pipewire-pulseaudio pipewire-utils wireplumber
groupadd --system pdx-dashboard
useradd -m -u 1000 -G pdx-dashboard dashboard
useradd -m -G wheel -s /bin/bash admin
chpasswd -e < admin.hash
passwd -l root
# The pinned Minimal image ships OpenSSH. Never provision a shared host identity.
install -d -m755 /etc/ssh/sshd_config.d
cat >/etc/ssh/sshd_config.d/10-xperia.conf <<'SSH'
PermitRootLogin no
PasswordAuthentication yes
PubkeyAuthentication yes
SSH
if [[ -f admin.pub ]]; then
    install -d -m700 -o admin -g admin /home/admin/.ssh
    install -m600 -o admin -g admin admin.pub /home/admin/.ssh/authorized_keys
fi
install -Dm755 pdx-dashboard /usr/local/bin/pdx-dashboard
install -Dm644 dashboard-languages.tsv /usr/local/share/pdx-dashboard/dashboard-languages.tsv
install -d /usr/local/libexec
install -Dm644 pdx-routing.conf /etc/NetworkManager/conf.d/20-xperia-routing.conf
install -d -m700 /etc/NetworkManager/system-connections
install -Dm644 wifi.sha256 /usr/local/share/pdx-wifi.sha256
install -m755 pdx-status-led pdx-touch pdx-device pdx-airplane pdx-low-battery pdx-usb-pause pdx-bluetooth pdx-wifi pdx-wifi-share pdx-install-vpn dashboard-blit.so /usr/local/libexec
install -m755 pdx-keys pdx-led /usr/bin
install -m755 brightness.sh /usr/bin/pdx-brightness
install -Dm755 pdx-speaker-calibration /usr/local/libexec/pdx-speaker-calibration
install -Dm644 pdx_ta.py /usr/local/libexec/pdx_ta.py
install -Dm755 pdx-nfc /usr/bin/pdx-nfc
install -Dm644 grub-boot-success.conf /etc/systemd/user/grub-boot-success.timer.d/condition.conf
install -Dm755 pdx-rtc /usr/local/libexec/pdx-rtc
install -Dm644 pdx-rtc-restore.conf /etc/systemd/system/pdx-rtc@restore.service.d/order.conf
install -m644 pdx-rtc-sync.timer /etc/systemd/system/
install -Dm755 pdx-alsa /usr/local/libexec/pdx-alsa
install -Dm644 90-alsa-restore.rules /etc/udev/rules.d/90-alsa-restore.rules
for unit in alsa-state alsa-restore; do
    install -Dm644 pdx-alsa.conf "/etc/systemd/system/$unit.service.d/pdx-alsa.conf"
done
install -Dm644 51-pdx-audio.conf /etc/wireplumber/wireplumber.conf.d/51-pdx-audio.conf
install -Dm755 speaker_status.py /usr/local/bin/pdx-speaker-status
install -Dm755 pdx-speaker-volume /usr/local/bin/pdx-speaker-volume
install -m644 pdx-idle.conf pdx-keys.sh /etc
install -Dm644 pdx-watchdog.conf /etc/systemd/system.conf.d/pdx-watchdog.conf
install -Dm644 -t /usr/share/alsa/ucm2/conf.d/sm8350 Xperia-PDX215.conf Xperia-PDX215-HiFi.conf
install -Dm644 pdx-keys.conf /etc/systemd/logind.conf.d/pdx-keys.conf
install -Dm644 dashboard.conf /etc/systemd/system/getty@tty1.service.d/dashboard.conf
install -m644 pdx-*.service pdx-usb-pause.timer pdx-poweroff.path /etc/systemd/system
install -Dm644 90-pdx-dashboard.rules /etc/udev/rules.d/90-pdx-dashboard.rules
install -d /etc/sudoers.d
echo 'dashboard ALL=(root) NOPASSWD: NOLOG_OUTPUT: /usr/local/libexec/pdx-wifi-share show, /usr/local/libexec/pdx-wifi-share start, /usr/local/libexec/pdx-wifi-share stop' > /etc/sudoers.d/pdx-wifi
echo 'dashboard ALL=(root) NOPASSWD: NOLOG_OUTPUT: /usr/local/libexec/pdx-airplane on, /usr/local/libexec/pdx-airplane off' > /etc/sudoers.d/pdx-airplane
chmod 0440 /etc/sudoers.d/pdx-wifi /etc/sudoers.d/pdx-airplane
visudo -c
echo "Installing firmware"
cp -r firmware/. /usr/lib/firmware/
# No donor filesystem identifiers, host keys, or VM connection profiles.
: >/etc/fstab
touch /etc/xperia-root
echo xperia >/etc/hostname
systemctl --root=/ add-wants sysinit.target pdx-rtc@restore.service
systemctl --root=/ enable pdx-rtc-sync.timer
systemctl --root=/ enable sshd.service systemd-oomd.service
systemctl --root=/ --global enable pipewire.socket pipewire-pulse.socket wireplumber.service
systemctl --root=/ mask initial-setup.service
systemctl --root=/ set-default multi-user.target
echo "Enabling services"
systemctl --root=/ enable pdx-airplane.service pdx-speaker-calibration.service pdx-bluetooth.service bluetooth.service NetworkManager.service ModemManager.service pdx-install-vpn.service pdx-wifi.service pdx-network-labels.service cockpit.socket getty@tty1.service pdx-status-led.service pdx-touch.service pdx-keys.service pdx-low-battery.service pdx-thermal.service
if rpm -q firewalld >/dev/null; then
    firewall-offline-cmd --add-service=cockpit
    firewall-offline-cmd --add-service=ssh
fi
# Check the installer outputs on the target architecture, without a display.
cd /
runuser -u dashboard -- python3 -B - <<'PY'
import runpy
g=runpy.run_path('/usr/local/bin/pdx-dashboard')['render'].__globals__
g['last_poll']=float('inf')
g['sample']()
assert g['language']=='en'
for page in range(len(g['tabs'])):
    g['render'](view=page)
PY
rm -f /etc/ssh/ssh_host_* /var/lib/systemd/random-seed /etc/NetworkManager/system-connections/*.nmconnection
rm -f /xperia-packages /etc/systemd/system/xperia-packages.service
rm -f /xperia-files.tar /xperia-provision /etc/systemd/system/xperia-provision.service
: >/etc/machine-id
echo "Labeling the installed files"
restorecon -RF /usr/local /usr/bin/pdx-* /etc /home /usr/lib/firmware /usr/share/alsa/ucm2/conf.d/sm8350
echo "Saving guest changes"
sync
echo XPERIA_PROVISION_OK >/dev/ttyAMA0
