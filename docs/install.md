# Build and install Fedora on the Xperia 1 III

This experimental port targets the **Sony XQ-BC52 (PDX215)** with the matching Sony firmware. Use a Linux workstation. Read the recovery and storage requirements before making changes.

1. [Prepare recovery and backups](#recovery-and-backups)
2. [Set up the workstation](#workstation-setup) and [import the Sony files](#import-from-android)
3. [Build and verify boot.img](#build-bootimg)
4. [Flash boot_a and reboot](#flash-boot_a) with the USB data cable connected
5. [Send Fedora over USB and choose a network](#install-fedora)
6. Confirm **one** destination on the phone — [internal UFS](#internal-ufs), [microSD](#microsd) or [a USB drive](#usb-drive)
7. [Connect to Fedora](#first-boot)

**Hardware validation is still pending for this installer.** In particular, USB enumeration after fastboot, the on-screen confirmation and switching the port to drive mode need testing on the handset. Keep an independent recovery route available.

The workstation needs Internet access for the build. The phone can complete installation offline. You need neither a wired LAN nor a workstation card reader.

## Recovery and backups

- Back up personal files, app data and authentication methods off the phone. Keep a verified copy of the original boot image for your exact build, the full matching Sony firmware and a tested way to restore it independently of Fedora. Check you can enter fastboot and recover without mounting userdata.
- Building files works with a locked bootloader. Flashing requires an unlocked bootloader. Check eligibility and consequences in [Sony's unlock guide](https://opendevices.sony.net/aosp-on-xperia-open-devices/get-started/unlock-bootloader). [Android bootloader unlocking resets user data](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking). This applies even when Fedora will live on removable storage. Import the Android files before unlocking.
- All targets replace the active **boot_a** image. A removable root preserves the contents of userdata during the Fedora image transfer, but does not provide dual boot. UFS installation replaces Android userdata. An intact B slot alone cannot recover erased user data.
- Confirm the [fastboot checks](#check-the-bootloader) and your recovery method before confirming the packaging prompt. Stop on any mismatch. Do not change the active slot, erase partitions, modify the GPT, flash B, vendor_boot, dtbo or vbmeta, or relock a modified phone.

## Workstation setup

Use a normal user account, a path without spaces and at least 35 GiB of free space. On Fedora install Git, then install the [kernel dependencies](https://github.com/aapokaapo/linux-sony-pdx215/blob/main/docs/distributions.md#build-host) and the additional tools below. Use a full checkout.

```sh
git clone https://github.com/aapokaapo/PDX215.git
cd PDX215
sudo dnf install android-tools golang openssh-clients distribution-gpg-keys gnupg2 gnupg2-verify xz e2fsprogs qemu-system-aarch64-core cpio rsync python3-pip python3-devel libyaml-devel swig
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python3 -m pip install dtschema
```

The first build fetches the pinned [board repository](https://github.com/aapokaapo/linux-sony-pdx215)
over HTTPS. A public checkout needs no GitHub account. To use a mirror, set
`KERNEL_REPO` to a Git URL that serves the commit in `boot/kernel.commit`.
Never put credentials in the repository URL.

Activate the environment again when opening another shell. For the kernel and device tree alone run `make`. Neither file can be flashed directly to boot_a. See the [advanced guide](advanced.md) for build diagnostics.

### USB access for the installer

Use a trusted computer and a direct USB data cable. The installer appears as a CDC ACM serial port after fastboot. You need read and write access to that port as your normal user. On a Fedora desktop with systemd-logind you can grant the active local user access and prevent modem probes by putting the following single line in `/etc/udev/rules.d/70-xperia-installer.rules` before connecting the phone.

```udev
SUBSYSTEM=="tty", KERNEL=="ttyACM*", ATTRS{idVendor}=="1d6b", ATTRS{idProduct}=="0104", ATTRS{product}=="Xperia Fedora installer", ENV{ID_MM_DEVICE_IGNORE}="1", TAG+="uaccess"
```

Run `sudo udevadm control --reload-rules` after adding the rule. This rule applies only to the installer. Android debugging and fastboot use different USB interfaces.

## Import from Android

Enable Developer options and USB debugging. Connect a data cable, accept the workstation fingerprint on the phone and select its authorized serial from the output below. Replace example values in quotes throughout this guide.

```sh
adb devices -l
export SERIAL='your-adb-serial'
adb -s "$SERIAL" shell getprop ro.product.model
make firmware
```

Verify XQ-BC52 before importing. The importer reads the [listed firmware files](../firmware/firmware.sha256) without root and caches the verified result locally. The phone build also runs the importer if needed. If Android denies access, extract the matching files from your own firmware, preserve their relative paths and set `export FIRMWARE=/absolute/path/to/lib/firmware`. The same hashes must pass. Never use another handset's calibration data.

The importer also checks `/vendor/firmware/{L,R}-cs35l41-dsp1-spk-prot.{wmfw,bin}`
for the [internal speakers](../fedora/README.md#internal-speakers).
To update a cache created before speaker support, run
`python3 -B firmware/phone.py --adb --firmware` with the authorized phone
attached. For a local firmware tree, place both programs and both tunings
in `cirrus/` as `cs35l41-dsp1-spk-prot-sony-pdx215-{l,r}.{wmfw,bin}`.
Omit all four if unavailable. An incomplete local set fails validation.
Leave TA on the phone. Fedora reads the factory records there on each boot.

The supported stock reference is XQ-BC52 Customized EEA **61.2.A.0.472A**. Place its original 96 MiB raw boot image at `stock/boot.img` or exactly one matching `boot_*.sin` under `stock/`. You can instead set `RECOVERY_BOOT` to the absolute path of the original image or SIN. Keep a separate verified raw backup for restoration. The packager checks the stock hash and header. A SIN archive cannot be flashed as a raw boot image.

## Check the bootloader

After importing the files, completing backups and following Sony's unlock procedure, enter bootloader mode. From authorized Android use `adb -s "$SERIAL" reboot bootloader`. Alternatively power off, hold Volume Up and connect the USB data cable. Use the actual fastboot serial, which can differ from the ADB serial.

```sh
fastboot devices
FB='your-fastboot-serial'
for field in product unlocked current-slot slot-retry-count:a slot-unbootable:a slot-successful:b slot-unbootable:b partition-size:boot_a
do
    fastboot -s "$FB" getvar "$field" || break
done
```

Compare every result. Stop if a value is missing, unexpected or ambiguous.

| Field | Required value |
| --- | --- |
| product | XQ-BC52 |
| unlocked | yes |
| current-slot | a |
| slot-retry-count:a | greater than zero |
| slot-unbootable:a | no |
| slot-successful:b | yes |
| slot-unbootable:b | no |
| partition-size:boot_a | 0x06000000 (96 MiB) |

Confirm you have a separate working recovery route. These flags describe bootloader state and cannot prove that Android will start. Do not leave a phone unattended in fastboot during a long build. Once the files are imported you can disconnect the powered-off phone until installation.

## Build boot.img

Choose a single command from the repository root. No command in this section writes to the phone.

| Destination | Full build |
| --- | --- |
| Internal UFS userdata | `make phone` (equivalent to `make phone TARGET=ufs` with no environment override) |
| Native microSD | `make phone TARGET=microsd` |
| External USB storage | `make phone TARGET=usb` |

For SSH key access add your **public** key to the same command, for example `make phone TARGET=microsd SSH_PUBLIC_KEY="$HOME/.ssh/id_ed25519.pub"`. Supply a single OpenSSH public key. SSH and Cockpit both accept the generated admin password.

The build downloads the pinned kernel and signed Fedora base, prepares Fedora and checks the chosen root. Enter `RECOVERY READY` only after verifying recovery, model, slot and partition size. The packager checks the device tree, memory layout, image size and unpacked payload. It uses Android boot header v1 and an appended DTB. The stock reference uses header v3. Bootloader acceptance remains experimental. Use `make prepare TARGET=usb` or another target to stop before packaging.

Verify all outputs **before** installing Fedora. Run these commands again immediately before flashing.

```sh
cmp boot/kernel.commit out/phone/source.commit &&
(cd out/phone && cat target && sha256sum -c SHA256SUMS && sha256sum -c boot.img.sha256) &&
test "$(stat -c %s out/phone/boot.img)" -le 100663296 &&
blkid -p -s TYPE -s UUID out/phone/fedora.ext4
```

Stop on failure. Confirm the printed target matches your choice and record the ext4 UUID. Save the complete `out/phone/` directory privately. Every preparation creates a fresh filesystem UUID, installation key and password. **Never mix builds** or rerun the build between flashing and installing.

## Flash boot_a

Fully charge the phone. For microSD, insert the dedicated card in the powered-off phone first. For external USB, leave the drive disconnected until the phone has received Fedora. Keep your backups separate from all installation media.

Return to fastboot. Optionally run `scripts/flash.sh "$FB"` to check the
selected device and build without writing. Add `--write` only after all
recovery checks to flash boot_a with interactive confirmation, or use the
manual commands below. Choose one method. Reboot separately after success.

Repeat [all bootloader checks](#check-the-bootloader) using the connected phone's serial and [verify the paired files](#build-bootimg) again. Confirm A is still active, the image fits and the recovery route remains available. Flash only the Android boot image.

```sh
fastboot -s "$FB" flash boot_a out/phone/boot.img
```

Wait for successful transfer **and** write results. On failure stop and keep fastboot available. On success reboot in a separate step.

```sh
fastboot -s "$FB" reboot
```

**Keep the cable connected for every destination, including USB.** When no matching Fedora root is present, the phone starts a RAM installer. If it already finds the paired root it starts Fedora directly.

## Install Fedora

From the same checkout, as the same user, run this immediately after rebooting.

```sh
make install
```

1. Check the printed destination against `out/phone/target`. This was fixed at build time. Type the exact confirmation shown, such as `INSTALL microsd`. You cannot override it with a different target at transfer time.
2. Choose a [network preference](#network-preference) and [optional VPN software](#optional-vpn-software). The workstation checks the build and connects to the matching installer automatically. Keep the installation key, boot image and admin password private. The transfer checks both peers and the image digest. The USB link carries the network settings **without encryption**. Use only a trusted direct connection.
3. Wait for verification in phone RAM. The phone allows up to five minutes for a USB connection and 30 minutes for the transfer once connected. The workstation finishing means the transfer succeeded. **The phone still needs to write Fedora.**
4. Follow the destination instructions below. Check the on-screen device, start offset (512-byte sectors), capacity and partition UUID where present. **Press and release Volume Up within 60 seconds only if the destination is correct.** To cancel, wait without pressing it. If the screen is unreadable or anything differs, let it cancel.
5. Keep the phone powered and leave the destination connected. The phone writes and verifies the image, saves the network settings and starts Fedora. Interrupting a write can destroy the previous data even if verification fails.

The destination must hold at least 7 GiB (7,516,192,768 bytes). The filesystem stays 7 GiB on larger media. Use dedicated removable media of at least 16 GB. The installer accepts a single existing partition or an unpartitioned device and overwrites that partition or device. Multiple candidate disks or partitions are rejected. Back up the **entire** medium before use. The installer never falls back to another storage type.

### Network preference

| Prompt choice | First boot |
| --- | --- |
| `wifi` (Enter) | Enter a visible SSID and a WPA2 Personal passphrase of 8–63 printable ASCII characters. Fedora saves a private NetworkManager profile and prefers Wi-Fi. |
| `mobile` | Enter your carrier APN and optionally a fallback Wi-Fi network for local access. Fedora prefers a home-network-only IPv4 profile. Automatic mobile data may incur charges. A working SIM and [Sony modem provisioning](advanced.md#cellular-data-experimental) are required. The installer does not provision the modem or unlock a SIM. |
| `ethernet` | Prefer wired DHCP when an adapter is available. |
| `auto` | Add no credentials. Available routes default to Ethernet, then Wi-Fi, then mobile. |

If the modem is unprovisioned, select Wi-Fi or supply the fallback SSID and passphrase. The fallback keeps a local Wi-Fi route while mobile data has priority for Internet traffic. A carrier may block inbound SSH and Cockpit even when mobile Internet works. See [network management](../fedora/README.md#network-management) to adjust the preference later.

### Optional VPN software

After the network prompt, `make install` asks which packages to install. Select any combination using numbers or names separated by commas or spaces. Names are case-insensitive.

| Input | Packages requested |
| --- | --- |
| Enter or `none` | None (default) |
| `all` | ZeroTier, WireGuard and Tailscale |
| `1` | ZeroTier One |
| `2` | WireGuard tools |
| `3` | Tailscale |
| `1,3` or `zerotier tailscale` | ZeroTier One and Tailscale |

The USB installation works offline. On first boot Fedora downloads selected packages and dependencies over the available Internet connection. **Mobile data charges may apply.** Selecting ZeroTier or Tailscale adds that vendor's package repository. With no selection the installer adds no vendor repositories and makes no VPN downloads. The kernel includes WireGuard and TUN support independently of this choice.

The installer does not join any network, supply VPN credentials or configure tunnels. See [first-boot package status and setup](../fedora/README.md#optional-vpn-software).

### Internal UFS

**This destroys Android userdata, including internal shared storage.** Compare the displayed partition details to the saved partition map for this handset. The installer requires a single existing UFS GPT partition named `userdata`, checks its geometry against the kernel and protects the other internal partitions. It leaves the GPT and slot selection intact. Do not start Android with Fedora on userdata.

### microSD

Leave the dedicated card in the phone's native slot throughout the transfer, installation and operation. Check that the on-screen target is `microsd`. A card in an external USB reader requires a USB build.

### USB drive

Wait until prompted after RAM verification. Unplug the computer cable and connect **only the intended drive** to the phone within 90 seconds using USB-C or an OTG adapter. The phone must switch to host mode and supply enough power. Use a powered hub if the drive requires one. Verify the destination after the swap and leave the drive connected while Fedora is running. On later boots connect it before powering on.

## First boot

Look for the phone's address on the dashboard Network page or the DHCP lease for `xperia` on your Wi-Fi or wired network. Use [SSH or Cockpit](../fedora/README.md#first-sign-in). Verify `findmnt -no SOURCE,FSTYPE,UUID /` against the recorded UUID and check `systemctl --failed`. Change the generated password with `passwd`.

If the device powers off or fails to start, stop after the first failure. Check power, media, target, UUID and checksums. [Android A/B retry handling](https://source.android.com/docs/core/ota/ab/ab_implement) can switch slots after failures. Do not assume Fedora marked a slot successful. Recheck the bootloader state before any retry.

If Android userdata is intact and slot A still passes all checks, restore the verified original **raw** boot_a backup using `fastboot -s "$FB" flash boot_a /path/to/verified-original-boot.img`. Confirm success before rebooting. After UFS replacement, a boot image alone cannot restore Android. Use your independently verified full Sony restoration procedure and data backup. Do not attempt to boot the other slot as a workaround.
