# SPDX-License-Identifier: GPL-2.0-only
.DEFAULT_GOAL := kernel
.PHONY: install test-install test-installer kernel check modules firmware prepare phone test test-dashboard

kernel:
	+./scripts/fetch-kernel.sh kernel

modules:
	+./scripts/fetch-kernel.sh bundle

check:
	+./scripts/fetch-kernel.sh check
	python3 -B -m unittest charge.tests.test_policy

# Export a shell environment path, never interpolate an ADB serial into shell code.
TARGET ?= ufs
export FIRMWARE SERIAL RECOVERY_BOOT TARGET SSH_PUBLIC_KEY
firmware:
	./scripts/extract-firmware.sh

prepare: firmware
	+./scripts/fetch-kernel.sh bundle
	./fedora/prepare-fedora.sh
	python3 -B -m fedora.build

install:
	python3 -B -m fedora.install

test-installer:
	cd installer && go test ./...
	python3 -B -m unittest tests.test_install tests.test_vpn

test-install: test-installer
	python3 -B -m tests.install_vm

phone: prepare
	python3 -B -m boot.package

test:
	python3 -B -m unittest tests.test_nfc tests.test_rtc tests.test_alsa firmware.tests.test_phone charge.tests.test_setting charge.tests.test_usb_pause tests.test_bluetooth tests.test_build tests.test_kernel tests.test_flash tests.test_speaker_playback tests.test_speaker_factory tests.test_speaker_profiles
	@mkdir -p out/tests
	$(CC) -I. -O2 -Wall -Wextra -Werror tests/storage.c -o out/tests/storage
	./out/tests/storage

test-dashboard:
	python3 -B dashboard/tests/test-status-led.py
	python3 -B dashboard/tests/test-settings.py
	python3 -B dashboard/tests/test-language.py
	python3 -B dashboard/tests/test-charge.py
	python3 -B fedora/tests/test-low-battery.py
	python3 -B dashboard/tests/test-dashboard.py
	python3 -B dashboard/tests/test-wifi-cache.py
	python3 -B dashboard/tests/test-airplane.py
	python3 -B dashboard/tests/test-touch.py
	python3 -B fedora/tests/test-wifi-share.py
	@mkdir -p out/tests
	$(CC) -O2 -Wall -Wextra -Werror -fPIC -shared dashboard/dashboard-blit.c -o out/tests/dashboard-blit.so
	python3 -B dashboard/tests/test-blit.py out/tests/dashboard-blit.so
