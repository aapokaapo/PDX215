# Advanced build and test guide

For the normal workflow use the [installation guide](install.md). The Fedora builder uses QEMU internally to configure ARM64 userspace and check a disposable copy. No interactive VM setup is required. A kernel-only build skips this work.

## Workstation checks

Use a recent Fedora workstation with the packages listed in [workstation setup](install.md#workstation-setup). Check the emulator if a build reports an unknown device.

```sh
qemu-system-aarch64 -device help | grep -E '"(ufs|ufs-lu|sdhci-pci|sd-card|qemu-xhci|usb-storage)"'
sfdisk --help | grep -- --sector-size
```

UFS tests require both `ufs` and `ufs-lu` plus support for 4096-byte logical sectors in sfdisk. The microSD test uses the PCI SDHCI controller and an SD card. The USB test uses xHCI and mass storage. The kernel includes the PCI drivers for these emulated controllers. The phone uses Qualcomm platform controllers. Set `QEMU` to an absolute path to select another compatible emulator.

## Development tests

From the repository root, activate the build environment and run the checks you need.

```sh
. .venv/bin/activate
make test
sudo dnf install python3-cairo python3-evdev python3-psutil python3-gobject python3-qrcode pango
make test-dashboard
```

`make test` checks kernel sources and patches, phone import, storage detection, power policy and packaging logic. The dashboard tests use simulated data.

## Test a Fedora build

Import the approved firmware first as described in the installation guide. Run one target at a time. Save any paired output privately before switching targets because each successful preparation replaces `out/phone/` build products and invalidates the previous boot image.

```sh
make prepare TARGET=ufs
(cd out/phone && cat target && sha256sum -c SHA256SUMS)
grep -aE 'Verified .* root|SSH admin login OK|XPERIA_CHECK_OK' out/fedora/check.log
```

Repeat with `TARGET=microsd` or `TARGET=usb`. For a cached build verify the source revision with `cmp kernel/linux-next.commit out/phone/linux-next.commit`. Preparation stops before boot image packaging.

The package phase uses networking to install Fedora packages in an ARM64 guest. Provisioning and the final check run without a network adapter. Inspect `out/fedora/packages.log`, `provision.log` and `check.log` as applicable. A verified cache can skip the package phase. Treat logs as private.

The final guest boots the built kernel and initramfs with a copy of the Fedora filesystem on the selected virtual device. For UFS it uses a synthetic GPT, verifies the sibling partition is read-only and checks that userdata is writable. The guest checks effective SSH settings, logs in as admin over loopback using a temporary key, checks the Cockpit HTTPS endpoint and renders the dashboard. The test key exists only on the disposable copy.

These checks do not establish bootloader compatibility, real media detection, USB power or role switching, networking on a physical LAN, display behavior, radio operation or battery safety. A recovery test on the actual handset remains essential.
