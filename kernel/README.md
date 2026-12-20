# ARM64 kernel

The reviewed ARM64 configuration selects Qualcomm and keeps the devices needed for the QEMU virt guest. The build rejects duplicate configuration keys, checks the initial state of both DSI hosts and verifies the inherited Sagami device states. Use the same [configuration check](check-config.sh) for diagnostic builds.


For a sparse checkout, select this directory with `git sparse-checkout set kernel`. The top-level Makefile is included. From the repository root run `make` for the kernel and DTB or `make modules` for the matching signed display, regulator and haptic modules. A kernel build alone needs neither a phone nor Fedora userspace.

On a Fedora workstation install these packages once.

```sh
sudo dnf install git curl make gcc clang llvm lld binutils bc bison flex openssl openssl-devel elfutils-libelf-devel dwarves dtc python3 gzip util-linux kmod perl
```

Allow at least 12 GiB free for this target. Use a simple path without spaces and an unprivileged account. Use `JOBS=4 make` to limit parallelism.

The build resolves [the pinned commit](linux-next.commit) against the tags advertised by linux-next. Set `LINUX_SRC` to an existing clean checkout at that exact commit to work from a cache. The build checks patch digests, duplicate targets, stable patch IDs and forward and reverse application. It compiles from a private copy under `out/standalone/src`. A changed revision, unreviewed configuration drift or mismatch in [the Sony module sources](modules.sources) stops the build.

Verify the result with `(cd out/standalone && sha256sum -c SHA256SUMS)`. The kernel is `build/arch/arm64/boot/Image.gz`, the board tree is `pdx215.dtb` and the optional modules are in `build/signed`. Keep the signing key private. Never mix kernels and modules across builds.

The raw kernel cannot be flashed as an Android image. For a full checkout see [the phone guide](../README.md).
