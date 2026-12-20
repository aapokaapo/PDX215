# Fedora on the Sony Xperia 1 III

Experimental build for **PDX215, XQ-BC52 only**. Build a pinned ARM64 Linux kernel by itself, or build a matching kernel, initramfs and Fedora Minimal filesystem with a touchscreen dashboard and Cockpit. The tools run on a Linux workstation. Unlocking and flashing are manual steps. The installer writes Fedora only after confirmation on both the workstation and the phone.

![Dashboard showing CPU history, memory, storage and network traffic](docs/images/overview.png)

*The dashboard renders these examples with simulated data. [View the portrait layouts](#dashboard) or [see the charge limit warning](fedora/README.md#battery-charge-limit).*

## Build targets

| Command from the repository root | Result |
| --- | --- |
| `make` | Kernel and device tree only. See [kernel setup](kernel/README.md). |
| `make modules` | Also build and sign the display, regulator and haptic drivers. |
| `make prepare` | Prepare the Fedora filesystem and matching initramfs. |
| `make phone` | Prepare Fedora and package `boot.img` after the recovery checks. |
| `make install` | After flashing, send the matching Fedora image and network settings over USB. |

## Install from Android

Start with the **[build, installation and flashing guide](docs/install.md)**. You need a Linux workstation and a USB data cable. The phone writes its own storage. You can leave the microSD card in the phone. No Ethernet adapter or desktop card reader is required.

After setup, choose **one** command. The target selects where Fedora will run. Building leaves the phone and storage media untouched.

| Fedora storage | Build command | Installation |
| --- | --- | --- |
| Internal UFS (default) | `make phone` | [Replace Android userdata](docs/install.md#internal-ufs) |
| Native microSD slot | `make phone TARGET=microsd` | [Install in the phone](docs/install.md#microsd) |
| External USB drive | `make phone TARGET=usb` | [Connect the drive after transfer](docs/install.md#usb-drive) |

**Back up the phone first.** Installing Fedora on UFS destroys the contents of Android userdata. Bootloader unlocking can erase data even with removable storage. Keep the matching `boot.img` and `fedora.ext4` together. Every build creates a new filesystem UUID and admin password.

After the [recovery and image checks](docs/install.md#check-the-bootloader), **flash only `boot_a`**, reboot with the cable attached and run **`make install`**. Choose Wi-Fi (default), experimental mobile data, Ethernet or automatic routing. You can also select [ZeroTier, WireGuard and Tailscale](docs/install.md#optional-vpn-software) individually or together. The default skips all three. The phone verifies the transfer in RAM before asking for Volume Up confirmation. For a USB drive, swap the cable for the drive when prompted. The [installer and network options](docs/install.md#install-fedora) explain the hardware requirements and limits.

Use [SSH or Cockpit](fedora/README.md#first-sign-in) to manage Fedora. Both are enabled. Keep `out/` and `stock/` private. They can contain firmware, credentials and signing keys.

## Experimental hardware support

| Feature | Evidence from the XQ-BC52 | Requirements |
| --- | --- | --- |
| Cellular data (experimental) | LTE carried ping and HTTPS traffic on a provisioned phone. A device owner also reports working 5G. | A working SIM, Sony modem provisioning, radio services and a carrier profile. |
| HEVC hardware encoding (experimental) | Qualcomm Venus encoded 720p and 1080p test video. The 1080p test decoded all 250 frames at 25 fps. | The matching Sony VPU firmware and FFmpeg with `hevc_v4l2m2m`. |

These results come from a development handset. A fresh Fedora installation needs additional setup. See [hardware test results and prerequisites](docs/advanced.md#physical-device-tests).

## Dashboard

Tap the CPU card to inspect each core. Swipe to Network to compare traffic and link speed, or open Settings to adjust the display and charging. Tap the version row in Settings for [system information](fedora/README.md#settings).

| Processor details | Network interfaces | Settings |
| --- | --- | --- |
| ![Per-core load and clock speeds](docs/images/processor.png) | ![Ethernet and Wi-Fi with example addresses](docs/images/network.png) | ![Orientation, sensor groups, software versions, dimming and charge limit](docs/images/settings.png) |
