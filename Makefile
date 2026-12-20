.DEFAULT_GOAL := kernel
.PHONY: install test-install test-installer kernel check modules firmware prepare phone test test-dashboard

kernel:
	./kernel/build.sh

modules:
	./kernel/build.sh --modules

check:
	./kernel/build.sh --check
	python3 -B -m unittest kernel.tests.test_phone

# Export a shell environment path, never interpolate an ADB serial into shell code.
TARGET ?= ufs
export FIRMWARE SERIAL RECOVERY_BOOT TARGET SSH_PUBLIC_KEY
firmware:
	python3 -B -m fedora.import_firmware

prepare: firmware
	./kernel/build.sh --modules
	python3 -B tools/check-graph.py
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

test: check
	python3 -B -m unittest charge.tests.test_policy charge.tests.test_setting tests.test_build
	@mkdir -p out/tests
	$(CC) -I. -O2 -Wall -Wextra -Werror tests/storage.c -o out/tests/storage
	./out/tests/storage

test-dashboard:
	python3 -B fedora/tests/test-settings.py
	python3 -B fedora/tests/test-language.py
	python3 -B fedora/tests/test-charge.py
	python3 -B fedora/tests/test-dashboard.py
	python3 -B fedora/tests/test-touch.py
	python3 -B fedora/tests/test-wifi-share.py
	@mkdir -p out/tests
	$(CC) -O2 -Wall -Wextra -Werror -fPIC -shared fedora/dashboard-blit.c -o out/tests/dashboard-blit.so
	python3 -B fedora/tests/test-blit.py out/tests/dashboard-blit.so
