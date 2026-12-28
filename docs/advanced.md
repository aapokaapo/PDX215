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
make check
sudo dnf install python3-cairo python3-evdev python3-psutil python3-gobject gobject-introspection python3-qrcode pango abattis-cantarell-fonts google-noto-sans-cjk-vf-fonts google-noto-sans-arabic-vf-fonts google-noto-sans-devanagari-vf-fonts
make test-dashboard
```

`make test` checks the firmware importer, checkout pinning, storage detection and packaging offline. `make check` fetches the pinned board repository and checks kernel sources, patches and charge policy integration. The dashboard tests use simulated data.

Run `make test-installer` for the Go and Python installer tests. Install Go 1.22 or newer and NetworkManager on the workstation to include offline parsing of Wi-Fi and mobile profiles. These tests use temporary files and a simulated peer.

## Test a Fedora build

Import the approved firmware first as described in the installation guide. Run one target at a time. Save any paired output privately before switching targets because each successful preparation replaces `out/phone/` build products and invalidates the previous boot image.

```sh
make prepare TARGET=ufs
(cd out/phone && cat target && sha256sum -c SHA256SUMS)
grep -aE 'Verified .* root|SSH admin login OK|XPERIA_CHECK_OK' out/fedora/check.log
```

Repeat with `TARGET=microsd` or `TARGET=usb`. For a cached build verify the source revision with `cmp boot/kernel.commit out/phone/source.commit`. Preparation stops before boot image packaging.

The package phase uses networking to install Fedora packages in an ARM64 guest. Provisioning and the final check run without a network adapter. Inspect `out/fedora/packages.log`, `provision.log` and `check.log` as applicable. A verified cache can skip the package phase. Treat logs as private.

The final guest boots the built kernel and initramfs with a copy of the Fedora filesystem on the selected virtual device. For UFS it uses a synthetic GPT, verifies the sibling partition is read-only and checks that userdata is writable. The guest checks effective SSH settings, logs in as admin over loopback using a temporary key, checks the Cockpit HTTPS endpoint and renders the dashboard. The test key exists only on the disposable copy.

### Test suspend and RTC wake in QEMU

Run `XPERIA_TEST_SLEEP=1 make prepare TARGET=ufs` to add two suspend-to-idle
cycles to the disposable Fedora test guest. Look for `XPERIA_SLEEP_OK` in
`out/fedora/check.log`. Each cycle requires a five-second PL031 alarm,
one new RTC interrupt, a completed suspend and an empty alarm after resume.
Debug kernels also report the wake IRQ. The check refuses to replace an
existing alarm. The guest timeout bounds a failed wake.

This tests the kernel and Fedora on QEMU virt. Xperia uses a PMK8350 RTC
and a different interrupt controller. Keep automatic suspend off until
the physical device can resume reliably.

### Test the USB installation path

After `make prepare`, run `make test-install` as a normal user. It uses the target saved in `out/phone/target`. Allow at least 16 GiB of extra disk space, 6 GiB of free RAM and time for a complete write and readback. Emulated SD storage can be particularly slow. For each additional target repeat preparation and the test. No packaged boot image or real storage device is required.

The builder checks that the 7 GiB image fits the 4 GiB staging area by counting nonzero 1 MiB blocks. The installer checks the digest over the full image, including skipped zero blocks.

The test sends the prepared image over a local Unix socket to a virtio serial port, installs it on a disposable disk, boots the installed root to the systemd power-off target and checks the Wi-Fi profile with debugfs. The microSD fixture includes a single existing partition. The USB fixture tests the mobile profile with fallback Wi-Fi on a bare drive. Only the emulated board uses this port and skips the physical Volume Up prompt. See `out/fedora/install-<target>.log`.

These checks do not establish bootloader compatibility, real media detection, USB power or role switching, networking on a physical LAN, display behavior, radio operation or battery safety. A recovery test on the actual handset remains essential.

## Physical device tests

The following results come from a provisioned Xperia 1 III XQ-BC52. The test phone and this project share the pinned kernel revision, Venus patch and VPU firmware digest. The installed kernel configuration and Fedora userspace differ from the current image. Fresh installations on each storage type still need hardware validation.

### Camera control buses

The kernel includes the SM8350 camera clock and CCI bus drivers. Both CCI
controllers remain disabled in the Xperia device tree. Fedora does not
configure sensor supplies, probe the buses or expose a camera capture
pipeline. The VM test checks driver registration only. See the
[camera wiring and offline checks](https://github.com/aapokaapo/linux-sony-pdx215/blob/main/docs/hardware.md#camera-control-buses)
for the Sony module descriptions and remaining hardware checks.

### USB-C DisplayPort (experimental)

The standard boot command line keeps the experimental 36-byte Sagami
notification handler in acknowledgement-only mode. The kernel includes
an opt-in two-lane route for a development build. See the
[kernel hardware notes](https://github.com/aapokaapo/linux-sony-pdx215/blob/main/docs/hardware.md#experimental-usb-c-displayport)
for the parameter, supported docks and test sequence. Check the current
setting with `cat /sys/module/pmic_glink_altmode/parameters/pdx215_dp`.
The default is `N`. The parameter is read-only after boot.

The dashboard still renders to the internal framebuffer. Detecting a DP
monitor does not automatically mirror that framebuffer or route audio.

### Wi-Fi QR cache

The dashboard prepares the QR matrix in memory after NetworkManager
activates Wi-Fi, including an already active connection at startup.
Opening Wi-Fi QR reuses the result. A disconnect, a new connection or a
profile change invalidates it. If the NetworkManager bindings are
unavailable, the dashboard requests a code on demand. Treat the displayed
code as a password. The dashboard does not save it to a file.

### NFC reader (experimental)

Run `pdx-nfc` to check registration of the built-in NXP controller on I2C15.
This only queries the controller state. A registered controller still needs
a successful power-up and a physical tag test.

With the controller off and no other NFC service using it, run
`sudo pdx-nfc --scan` and hold a known NFC tag near the phone. The command
requests initiator mode for up to ten seconds and checks the kernel's
discovery result. It never prints or saves tag IDs, reads tag contents,
writes tags, requests secure-element access or downloads firmware.
It refuses an already powered reader and requests shutdown after the scan.
Exit status 0 indicates a detected target, 2 means timeout and 1 indicates
a setup or controller error. Run `pdx-nfc` again to verify power is off.

The QEMU build check verifies Linux NFC family discovery and the missing
controller response. On an XQ-BC52 development handset, a physical tag
was detected on the second attempt using a longer polling window.
The controller returned to the powered-off state. Tag contents were
not tested.

### Cellular data (experimental)

The kernel includes QRTR, IPA, RMNET and the Qualcomm remote processor driver. The firmware manifest includes the IPA firmware. Bringing up the modem also requires the matching Sony modem firmware, the handset's own calibration and identity data, Sony service support, ModemManager, NetworkManager WWAN and a suitable SIM and APN. The base image does not provision this entire sequence. Never copy identity data between devices.

On the development handset, an earlier SIM1 test registered on LTE and routed traffic through the mobile interface while Wi-Fi remained the default route. Three pings returned and the HTTPS request passed certificate validation with HTTP 200. The device owner reports that 5G works. The recorded data test establishes LTE traffic only. No new cellular session was attempted during the HEVC checks. Voice calls, SMS, automatic failover and IPv6 remain unverified.

### HEVC hardware encoding (experimental)

Run the [manual HEVC test](../fedora/tests/test-hevc.sh) on an idle phone with a verified recovery route. Earlier driver revisions could reset the device. The test needs an accessible Qualcomm Venus encoder, FFmpeg and ffprobe with V4L2 M2M, lavfi, the PSNR filter and the HEVC metadata bitstream filter. Allow 64 MiB of temporary space. Use an account with access to the encoder.

```sh
sh fedora/tests/test-hevc.sh --hardware
```

The test generates ten seconds of 1080p video at 25 fps, pads the NV12 input to 1088 lines and signals the visible crop in the HEVC stream. It checks FFmpeg's selected driver, remuxes MPEG-TS to Matroska, decodes all frames and compares them with the generated source. It removes the temporary files on exit.

On the physical handset, FFmpeg reported `qcom-venus`. All 250 frames decoded at 1920 × 1080 with 40 ms timestamp spacing and a mean frame PSNR of 42.63 dB. A separate end-to-end editing test removed two seconds from a synthetic ten-second transport stream. The output contained 200 HEVC frames and Opus audio, with a 9 ms difference between track end times. Long recordings, interlaced TV input, thermal stability and recovery after interruption need further testing.


## Kernel boundary

The [board commit](../boot/kernel.commit) selects linux-sony-pdx215.
Its `kernel.version` selects linux-next. Set `KERNEL_DIR` to an existing
clean checkout at the board commit, or let [the fetcher](../scripts/fetch-kernel.sh)
place it under `out/linux-sony-pdx215/`. Set `LINUX_SRC` only for an existing
clean linux-next tree. If a pin changes, move the old optional checkout
aside and fetch again. No local branch is reset automatically.

`make modules` runs the board repository's `make bundle`. The Fedora build
checks the bundle manifest and both revisions. Its C programs compile
against exported headers and its initramfs includes three signed drivers.
The full module package is optional and is never copied into the phone image.
The installation directory records the board revision in `source.commit`
and the upstream Linux revision in `kernel.version`. No kernel checkout
or network connection is needed while sending an already verified image.

## Alternative base filesystem

With mkosi installed, run `scripts/build-rootfs.sh summary` to inspect
the [ARM64 profile](../mkosi.conf) and `scripts/build-rootfs.sh build`
to generate a directory under `out/mkosi/`. It includes a minimal
Fedora package selection, networking, Cockpit and [static files](../mkosi.extra/).
It is a development base without device firmware, provisioning or a paired
installer. Use `make phone` for the tested installation flow.

For a separate Fedora root with the full kernel RPM installed, the
[dracut example](../dracut/pdx215.conf) can include the three early drivers
in that system's initramfs. Load the display handover only on the correct
panel. The phone installer uses [its own PID 1](../boot/init.c) for
USB transfer, filesystem identity checks and protection of other partitions.
Keep that initramfs paired with the Fedora image.

## Automatic USB input pause

The dashboard charge limit controls battery charging. On a tested
high-speed USB 2.0 standard downstream port (SDP) with a 500 mA input
limit, the phone can also temporarily run on battery while keeping the
USB data link. Enable the optional timer on the phone to check after
boot and every five seconds while idle.

```sh
sudo systemctl enable --now pdx-usb-pause.timer
sudo journalctl -u pdx-usb-pause.service -f
```

Above the dashboard limit, the service pauses USB input once
Battery Care confirms a zero charge current limit. It restores input
at or below the limit. With the default 80% setting, USB input pauses at
81% and returns at 80%. A 100% limit leaves USB input enabled.
Restoring USB input lets the external source power
the system. Battery charging has its own five-point resume margin and
a renewable 30-minute hold. The service reads the current setting every five
seconds during a pause, including when you change it in Settings.

Loss of the verified pause, a changed USB configuration or three
consecutive nonzero input current readings ends the cycle. Each run is
limited to four hours. The timer checks again after a cycle ends.
To disable monitoring and restore input immediately, run both commands.

```sh
sudo systemctl disable --now pdx-usb-pause.timer
sudo systemctl stop pdx-usb-pause.service
```

On exit, systemd also runs a recovery step. It restores 500 mA only
on a configured high-speed SDP reporting sufficient current and a zero
input limit. It leaves other USB types and nonzero input limits alone.
If the cable or port changes, check the new connection separately.
Verify the actual input limit and current on the phone.

```sh
cat /sys/class/power_supply/qcom-battmgr-usb/input_current_limit
cat /sys/class/power_supply/qcom-battmgr-usb/current_now
```

Both readings are in microamps. The normal battery charging policy
continues to run independently.

### Airplane mode

Use **Settings → Airplane mode** on the phone. Wi-Fi (including the hotspot), mobile broadband, Bluetooth and NFC are blocked. USB and Ethernet stay available. A wireless management session will disconnect. The airplane icon indicates the requested mode. An amber exclamation mark means that shutdown of at least one radio could not be confirmed.

The service monitors rfkill changes and rechecks NetworkManager while the mode is active. The root-only snapshot in `/var/lib/pdx-airplane/restore.json` persists across restarts. It contains radio settings and the active Wi-Fi profile UUID, without credentials. Turning the mode off restores prior settings and requests the same Wi-Fi profile if available. Reconnection depends on range and the peer device. A running cellular modem must report low power or off through ModemManager for verification. The physical test covered Wi-Fi, Bluetooth and NFC with the baseband offline.

From a wired root session use `/usr/local/libexec/pdx-airplane off` to restore the saved settings.
