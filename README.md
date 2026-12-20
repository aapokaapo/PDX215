# Fedora on the Sony Xperia 1 III

Experimental build for **PDX215, XQ-BC52 only**. Build a pinned ARM64 Linux kernel by itself, or build a matching kernel, initramfs and Fedora Minimal USB filesystem with a touchscreen dashboard and Cockpit. The tools run on a Linux workstation. They do not unlock, flash or repartition a phone.

![Dashboard showing CPU history, memory, storage and network traffic](docs/images/overview.png)

*The dashboard renders these examples with simulated data. [View the portrait layouts](#dashboard) or [see the charge limit warning](fedora/README.md#battery-charge-limit).*

## Build targets

| Command from the repository root | Result |
| --- | --- |
| `make` | Kernel and device tree only. See [kernel setup](kernel/README.md). |
| `make modules` | Also build and sign the display, regulator and haptic drivers. |
| `make prepare` | Build and test the Fedora files and initramfs in ARM64 QEMU. |
| `make phone` | Run the full preparation, validate the device tree and package an Android boot image after recovery checks. |

## Starting from Android

1. Back up the phone off-device. Keep the matching original Sony firmware and a tested recovery route available independently of Fedora. Unlocking a bootloader can erase all user data. No unlock is necessary to build the files.
2. Clone the repository and enter it. Use an ordinary user, a path without spaces and at least 35 GiB of free space. On a Fedora workstation install the [kernel build dependencies](kernel/README.md) and these additional tools.

```sh
git clone https://github.com/aapokaapo/PDX215.git
cd PDX215
sudo dnf install android-tools distribution-gpg-keys gnupg2 gnupg2-verify xz e2fsprogs qemu-system-aarch64-core cpio rsync python3-pip python3-devel libyaml-devel swig
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python3 -m pip install dtschema
```

3. In Android enable developer options and USB debugging. Connect a data cable, accept the workstation fingerprint on the phone and check that `adb devices -l` shows one authorized device. The importer reads a fixed set of files and verifies them against [the firmware manifest](kernel/firmware.sha256). It does not request root. With multiple devices set `SERIAL` to the intended ADB serial. A successful import is cached locally.
4. Use the matching Sony XQ-BC52 Customized EEA firmware (61.2.A.0.472A). Place its original `boot_*.sin` under `stock/`, or the unmodified raw 96 MiB boot image at `stock/boot.img`. Alternatively set `RECOVERY_BOOT` to the file path. The packager verifies the exact digest and stock header. If Android denies file access, supply an extracted firmware directory with the relative paths and hashes listed in the manifest using `FIRMWARE=/absolute/path/to/lib/firmware`. Do not substitute calibration files from another handset.

Run the complete build with one command.

```sh
make phone
```

The first build fetches pinned sources and a signed Fedora image, then installs packages inside QEMU. Allow time for emulation. The packaging prompt requires manual verification of the model, boot layout, 96 MiB boot partition and your recovery method. Only enter `RECOVERY READY` once these checks pass. The experimental Linux image uses header version 1 with an appended DTB. The checked stock reference uses header version 3. A matching backup alone cannot prove that the bootloader will accept the Linux image.

## Using the outputs

Verify the results locally with `(cd out/phone && sha256sum -c SHA256SUMS && sha256sum -c boot.img.sha256)`. For `make prepare` omit the second check. Keep the complete set together. Each preparation generates a new root UUID and admin password.

* `out/phone/fedora.ext4` is a 7 GiB filesystem. Restore it to a dedicated empty external USB drive, for example with GNOME Disks **Restore Disk Image**. This overwrites the selected destination. Verify its model and capacity first. Keep the phone's internal storage and microSD untouched.
* `out/phone/boot.img` contains the kernel, device tree and matching initramfs. Keep it on the workstation until you have a verified device-specific boot and restore procedure. There is no automated flashing step. Do not write the raw kernel or filesystem to a boot partition.
* Connect the paired USB drive through a powered USB-C hub and leave it attached while Fedora runs. Use Ethernet with DHCP for first access. The initramfs selects external USB storage by UUID and checks the filesystem read-only first. An absent or invalid root leads to a diagnostic message and poweroff.
* See [Fedora and Cockpit](fedora/README.md) for administration and dashboard settings. Keep `out/` and `stock/` private. They can contain firmware, credentials and module signing keys.

This USB-root configuration is a preview. VM tests exercise the boot path and services. They cannot establish physical display, USB power, radio, battery or bootloader compatibility. Keep recovery media available. Cellular service and hardware video encoding are outside this build.

## Dashboard

Tap the CPU card to inspect each core. Swipe to Network to compare traffic and link speed, or open Settings to adjust the display and charging.

| Processor details | Network interfaces | Settings |
| --- | --- | --- |
| ![Per-core load and clock speeds](docs/images/processor.png) | ![Ethernet and Wi-Fi with example addresses](docs/images/network.png) | ![Orientation, sensor groups, dimming and charge limit](docs/images/settings.png) |

## Tests

Run `make test` for kernel, import, charging and build checks. Use `make test-dashboard` with the Python desktop dependencies listed in [the package script](fedora/packages.sh). Tests use simulated data. The full build checks Cockpit over HTTPS and renders dashboard pages inside an isolated ARM64 guest.
