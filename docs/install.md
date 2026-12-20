# Build and install Fedora on the Xperia 1 III

This experimental port targets the **Sony XQ-BC52 (PDX215)** with the matching Sony firmware. Use a Linux workstation. Read the recovery and storage requirements before making changes.

1. [Prepare recovery and backups](#recovery-and-backups)
2. [Set up the workstation](#workstation-setup) and [import the Sony files](#import-from-android)
3. [Build and verify boot.img](#build-bootimg)
4. Install Fedora on **one** destination — [internal UFS](#internal-ufs), [microSD](#microsd) or [a USB drive](#usb-drive)
5. [Flash boot_a](#flash-boot_a) and [connect to Fedora](#first-boot)

## Recovery and backups

- Back up personal files, app data and authentication methods off the phone. Keep a verified copy of the original boot image for your exact build, the full matching Sony firmware and a tested way to restore it independently of Fedora. Check you can enter fastboot and recover without mounting userdata.
- Building files works with a locked bootloader. Flashing requires an unlocked bootloader. Check eligibility and consequences in [Sony's unlock guide](https://opendevices.sony.net/aosp-on-xperia-open-devices/get-started/unlock-bootloader). [Android bootloader unlocking resets user data](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking). This applies even when Fedora will live on removable storage. Import the Android files before unlocking.
- All targets replace the active **boot_a** image. A removable root preserves the contents of userdata during the Fedora image transfer, but does not provide dual boot. UFS installation replaces Android userdata. An intact B slot alone cannot recover erased user data.
- Confirm the [fastboot checks](#check-the-bootloader) and your recovery method before confirming the packaging prompt. Stop on any mismatch. Do not change the active slot, erase partitions, modify the GPT, flash B, vendor_boot, dtbo or vbmeta, or relock a modified phone.

## Workstation setup

Use a normal user account, a path without spaces and at least 35 GiB of free space. On Fedora install Git, then install the [kernel dependencies](../kernel/README.md) and the additional tools below. Install GNOME Disks for the graphical image restore steps. Use a full checkout.

```sh
git clone https://github.com/aapokaapo/PDX215.git
cd PDX215
sudo dnf install android-tools openssh-clients distribution-gpg-keys gnupg2 gnupg2-verify xz e2fsprogs qemu-system-aarch64-core cpio rsync python3-pip python3-devel libyaml-devel swig
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python3 -m pip install dtschema
```

Activate the environment again when opening another shell. For the kernel and device tree alone run `make`. Neither file can be flashed directly to boot_a. See the [advanced guide](advanced.md) for build diagnostics.

## Import from Android

Enable Developer options and USB debugging. Connect a data cable, accept the workstation fingerprint on the phone and select its authorized serial from the output below. Replace example values in quotes throughout this guide.

```sh
adb devices -l
export SERIAL='your-adb-serial'
adb -s "$SERIAL" shell getprop ro.product.model
make firmware
```

Verify XQ-BC52 before importing. The importer reads the [listed firmware files](../kernel/firmware.sha256) without root and caches the verified result locally. The phone build also runs the importer if needed. If Android denies access, extract the matching files from your own firmware, preserve their relative paths and set `export FIRMWARE=/absolute/path/to/lib/firmware`. The same hashes must pass. Never use another handset's calibration data.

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
cmp kernel/linux-next.commit out/phone/linux-next.commit &&
(cd out/phone && cat target && sha256sum -c SHA256SUMS && sha256sum -c boot.img.sha256) &&
test "$(stat -c %s out/phone/boot.img)" -le 100663296 &&
blkid -p -s TYPE -s UUID out/phone/fedora.ext4
```

Stop on failure. Confirm the printed target matches your choice and record the ext4 UUID. Save the complete `out/phone/` directory privately. Every preparation creates a fresh filesystem UUID and password. **Never mix builds** or rerun the build between installing the filesystem and flashing its boot image.

## Install Fedora

`fedora.ext4` is a 7 GiB filesystem image. Restore the image to the selected destination. Copying it as a file into an existing filesystem will not boot. Restoring it **overwrites the selected destination**. The filesystem stays 7 GiB even on larger media. The initramfs checks both the selected storage type and the UUID. It checks the Fedora marker on a read-only mount before starting the system. It never switches to another storage type.

### Internal UFS

**This destroys Android userdata, including internal shared storage.** This route requires an independently tested recovery environment that runs without userdata and can restore a raw image to one unmounted partition. The project does not supply that environment. If you lack it, choose microSD or USB before building.

1. Boot the independent recovery. Keep userdata unmounted and disable automatic mounting. In its shell inspect `lsblk -b -o PATH,PKNAME,TYPE,SIZE,START,LOG-SEC,PARTLABEL,PARTUUID,MOUNTPOINTS`. Compare with the saved partition map for this handset. Require exactly one existing UFS GPT partition named `userdata`. Verify parent, start, size, PARTUUID, 4096-byte logical sectors and at least 7516192768 bytes. Never infer the destination from a disk number.
2. In recovery, make the verified `fedora.ext4` available from a separate drive that supports files over 4 GiB. Check its SHA-256 against the workstation manifest. Use recovery's raw image restore feature with **only the existing userdata partition** as destination. Keep every other partition protected. Cancel if the tool offers only a whole disk, a format operation, a partition change or an Android update installer.
3. Alternatively, if recovery can export **only** that unmounted partition as a USB mass-storage device, verify its exact byte size and identity on the workstation. Use the [image restore steps](#restore-and-verify-an-image) on this export alone. Never export the entire UFS disk for this operation.
4. In recovery verify the same GPT identity, start and size again. Run `blkid -p -s TYPE -s UUID /path/to/verified-userdata` on the unmounted partition. Require ext4 and the UUID recorded during the build. Return directly to fastboot. **Do not start Android with Fedora on userdata.**

### microSD

Use a dedicated card, preferably 16 GB or larger. Connect it to the workstation in a card reader. Follow [restore and verification](#restore-and-verify-an-image), safely eject it and put it in the powered-off phone's native microSD slot. A card used through a USB reader on the phone requires a USB build.

### USB drive

Use a dedicated drive, preferably 16 GB or larger. Follow [restore and verification](#restore-and-verify-an-image) and safely eject it. Have a powered USB-C host hub ready with the drive connected. The phone's port is needed for fastboot until reboot. Keep the drive connected throughout Fedora operation.

### Restore and verify an image

1. On the workstation compare `lsblk -b -o PATH,MODEL,SERIAL,TRAN,SIZE,TYPE,MOUNTPOINTS` before and after connecting the target. Confirm the exact model, serial where available and capacity. Disconnect unrelated removable disks. Stop if unsure. Unmount any automatically mounted filesystems on the target.
2. In GNOME Disks select the dedicated device, check its identity again and choose **Restore Disk Image…** from the drive menu. Select `out/phone/fedora.ext4` and confirm only after checking the destination. This replaces the contents of that device, including any partition table. For a recovery export, the device must represent only userdata.
3. Wait until writing finishes. Run `sync` and `sudo blkid -p -s TYPE -s UUID /path/to/verified-device` using the actual destination path. Require ext4 and exactly the UUID recorded above. Safely eject the device or end the recovery export.

## Flash boot_a

With Fedora installed, return to fastboot. Repeat [all bootloader checks](#check-the-bootloader) using the connected phone's serial and [verify the paired files](#build-bootimg) again. Confirm A is still active, the image fits and the recovery route remains available. Flash only the Android boot image.

```sh
fastboot -s "$FB" flash boot_a out/phone/boot.img
```

Wait for successful transfer **and** write results. On failure stop and keep fastboot available. On success, make sure the selected storage is ready. Reboot in a separate step.

```sh
fastboot -s "$FB" reboot
```

For USB, immediately replace the workstation cable with the powered hub and drive. The initramfs waits up to about 90 seconds for its paired root.

## First boot

Connect Ethernet with DHCP on a trusted network. Find the lease for `xperia` and use [SSH or Cockpit](../fedora/README.md#first-sign-in). Verify `findmnt -no SOURCE,FSTYPE,UUID /` against the recorded UUID and check `systemctl --failed`. Change the generated password with `passwd`.

If the device powers off or fails to start, stop after the first failure. Check power, media, target, UUID and checksums. [Android A/B retry handling](https://source.android.com/docs/core/ota/ab/ab_implement) can switch slots after failures. Do not assume Fedora marked a slot successful. Recheck the bootloader state before any retry.

If Android userdata is intact and slot A still passes all checks, restore the verified original **raw** boot_a backup using `fastboot -s "$FB" flash boot_a /path/to/verified-original-boot.img`. Confirm success before rebooting. After UFS replacement, a boot image alone cannot restore Android. Use your independently verified full Sony restoration procedure and data backup. Do not attempt to boot the other slot as a workaround.
