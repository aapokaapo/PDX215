#!/usr/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Runs only in the throwaway ARM64 build VM. The host checks a success marker.
set -euo pipefail
test "$(uname -m)" = aarch64
test "$(findmnt -no SOURCE /)" = /dev/vda
echo "ARM64 guest setup"
test "$(cat /sys/block/vda/serial)" = xperia-build
export LC_ALL=C.UTF-8
nm-online --timeout=90
dnf -y --setopt=install_weak_deps=False --setopt=gpgcheck=True install \
    NetworkManager-wwan ModemManager mobile-broadband-provider-info libqmi-utils \
    zram-generator-defaults systemd-oomd-defaults cryptsetup \
    alsa-utils alsa-ucm alsa-ucm-utils pipewire pipewire-alsa pipewire-pulseaudio pipewire-utils wireplumber \
    cockpit cockpit-system NetworkManager-wifi bluez atheros-firmware podman sudo iproute \
    python3-cairo python3-evdev python3-psutil python3-qrcode python3-gobject \
    gobject-introspection pango abattis-cantarell-fonts google-noto-sans-cjk-vf-fonts \
    google-noto-sans-arabic-vf-fonts google-noto-sans-devanagari-vf-fonts
rpm -q alsa-utils alsa-ucm alsa-ucm-utils pipewire pipewire-alsa pipewire-pulseaudio pipewire-utils wireplumber
rpm -q bluez atheros-firmware cockpit cockpit-system podman NetworkManager-wwan ModemManager mobile-broadband-provider-info libqmi-utils
python3 -I -c 'import evdev, cairo, psutil, qrcode, gi; gi.require_version("PangoCairo","1.0"); from gi.repository import PangoCairo; import gi._gi_cairo'
dnf clean all
sync
echo XPERIA_PACKAGES_OK >/dev/ttyAMA0
