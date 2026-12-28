# Fedora on the Sony Xperia 1 III

Experimental Fedora Minimal ARM64 installer and touchscreen dashboard for
**PDX215, XQ-BC52 only**. SSH and Cockpit are enabled. The installer writes
Fedora only after confirmation on both the workstation and the phone.

The board kernel lives in [linux-sony-pdx215](https://github.com/aapokaapo/linux-sony-pdx215). For Debian,
postmarketOS or another distribution, start with that repository. This
checkout fetches the [pinned board revision](boot/kernel.commit) automatically.
If you already have an older checkout in `out/linux-sony-pdx215`, move it
aside before rebuilding or set `KERNEL_DIR` to a clean checkout at the pinned revision.

![Dashboard showing uptime, CPU and memory history, accelerator activity, an example Podman pod, storage and network traffic](docs/images/overview.png)

*The dashboard renders these examples with simulated data. [View the portrait layouts](#dashboard) or [see the charge limit warning](fedora/README.md#battery-charge-limit).*

## Build targets

| Command from the repository root | Result |
| --- | --- |
| `make` | Build only the [kernel and DTB](https://github.com/aapokaapo/linux-sony-pdx215). |
| `make modules` | Prepare the kernel bundle with the three signed early drivers and headers. |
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

The Fedora image includes [ALSA profiles for wired audio and microphones](fedora/README.md#wired-audio-and-microphones).
The [experimental speaker route](fedora/README.md#internal-speakers) loads the handset’s own factory calibration automatically at boot when matching protection firmware was imported.

## Experimental hardware support

| Feature | Evidence from the XQ-BC52 | Requirements |
| --- | --- | --- |
| Cellular data (experimental) | LTE carried ping and HTTPS traffic on a provisioned phone. A device owner also reports working 5G. | A working SIM, Sony modem provisioning, radio services and a carrier profile. |
| HEVC hardware encoding (experimental) | Qualcomm Venus encoded 720p and 1080p test video. The 1080p test decoded all 250 frames at 25 fps. | The matching Sony VPU firmware and FFmpeg with `hevc_v4l2m2m`. |

These results come from a development handset. A fresh Fedora installation needs additional setup. See [hardware test results and prerequisites](docs/advanced.md#physical-device-tests).

## Source layout

| Directory | Purpose |
| --- | --- |
| [dashboard](dashboard/) | Touch interface, translations, rendering and tests |
| [firmware](firmware/) | Read-only phone import and approved firmware hashes |
| [boot](boot/) | Early userspace, device checks and boot image settings |
| [fedora](fedora/) | Root filesystem preparation, image verification and setup |
| [systemd](systemd/) | Services, paths and login settings |
| [installer](installer/) | ARM64 RAM installer and USB transfer |
| [scripts](scripts/) | Kernel checkout, compilation and manual flashing checks |

## Dashboard

Tap CPU in the overview to inspect each core. Swipe to Network to compare traffic and link speeds or tap **Connect** to reconnect an adapter. Scroll through Settings to adjust the display and charging or open [system information](fedora/README.md#settings).

| Processor details | Network interfaces | Settings |
| --- | --- | --- |
| ![Per-core load and clock speeds](docs/images/processor.png) | ![Active Ethernet and Wi-Fi connections with example addresses and a Connect button](docs/images/network.png) | ![Scrollable settings for language, orientation, dimming, charge limit, airplane mode and sensor groups](docs/images/settings.png) |

## Contributing

You can help with [translations, installer tests or documentation](CONTRIBUTING.md) without a phone.
Read the [code of conduct](CODE_OF_CONDUCT.md) and [security reporting instructions](SECURITY.md).
Original project work is licensed under [GPL-2.0-only](LICENSE). See [licensing and sources](LICENSING.md) for exceptions.
