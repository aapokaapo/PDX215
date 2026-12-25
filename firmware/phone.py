#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read only the PDX215 kernel configuration and optional allowlisted firmware."""

import argparse
import gzip
import hashlib
import io
import os
import re
import shlex
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIMIT = 64 * 1024**2
SPLIT = {"adsp": 27, "cdsp": 17, "ipa_fws": 5, "vpu20_4v": 20}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def speaker_firmware():
    """Only Sony protection images. None of these files contain TA records."""
    hashes = {
        "wmfw": "beb2cd753ac109e568f01213161ccfdab04ad527456b8ee6e2e55c80560f88ba",
        "L": "a8024721cca0e67d662596e0cfc5bb7a0eb10bc5d8f2529e4a5ac4014e95bb82",
        "R": "069ffe5ea84abf135f221bcf05c660e84743a72b62d4a9fbbf3a06ab19236076",
    }
    return {
        f"cirrus/cs35l41-dsp1-spk-prot-sony-pdx215-{side.lower()}.{ext}":
        (f"{side}-cs35l41-dsp1-spk-prot.{ext}", hashes["wmfw" if ext == "wmfw" else side])
        for side in "LR" for ext in ("wmfw", "bin")
    }


def read_speakers(cmd, android):
    pair = {}
    for dest, (source, sha) in speaker_firmware().items():
        data = read_firmware(cmd, android, source if android else dest)
        if not data or digest(data) != sha:
            print("No matching stereo protection set. Skipping speaker import.")
            return {}
        pair[dest] = data
    return pair


def firmware():
    entries = {}
    for line in (HERE / "firmware.sha256").read_text().splitlines():
        sha, path = line.split()
        if not re.fullmatch(r"[a-f0-9]{64}", sha) or not re.fullmatch(
            r"(?:qcom/(?:sm8350/Sony/sagami/)?|ath11k/WCN6855/hw1\.1/)?[a-z0-9_]+\.(?:bin|mbn|mdt|fw|wmfw|b0[012])",
            path,
        ):
            raise ValueError("Invalid firmware manifest")
        if path in entries:
            raise ValueError(f"Duplicate firmware path: {path}")
        entries[path] = sha
    yield from entries.items()


def run(cmd, command):
    return subprocess.check_output(
        [*cmd, command], stdin=subprocess.DEVNULL, timeout=90
    )


def adb_command(serial):
    listing = subprocess.check_output(["adb", "devices"], text=True, timeout=20)
    devices = {}
    for line in listing.splitlines():
        if not line.strip() or line.startswith(("List of devices", "*")):
            continue
        name, _, state = line.partition("\t")
        devices[name] = state.strip()
    if serial is None:
        if len(devices) != 1:
            raise ValueError(
                "Connect one Android device or select one with --serial (adb devices)"
            )
        serial = next(iter(devices))
    if devices.get(serial) != "device":
        raise ValueError(
            "ADB device missing or unauthorized. Unlock the screen, allow USB debugging and check adb devices."
        )
    return ["adb", "-s", serial, "shell", "-T"]


def identify(cmd, android):
    if android:
        model = run(cmd, "getprop ro.product.model").strip()
        if model != b"XQ-BC52":
            raise ValueError("Expected Android XQ-BC52")
        info = ["model=XQ-BC52"]
        for prop in ("ro.build.version.release", "ro.build.version.incremental"):
            value = run(cmd, "getprop " + prop).strip()
            if re.fullmatch(rb"[A-Za-z0-9._+-]{1,128}", value):
                info.append(prop + "=" + value.decode("ascii"))
        return ("\n".join(info) + "\n").encode()
    else:
        model = run(cmd, "cat /proc/device-tree/model").rstrip(b"\x00\n")
        compat = run(cmd, "cat /proc/device-tree/compatible").split(b"\x00")
        if model != b"Sony Xperia 1 III" or b"sony,pdx215-generic" not in compat:
            raise ValueError("Expected Linux Sony Xperia 1 III / pdx215-generic")


def read_first(cmd, paths, limit=LIMIT):
    # All paths come from the local allowlist. No su, adb root, mounts or devices.
    files = " ".join(shlex.quote(path) for path in paths)
    try:
        result = run(
            cmd,
            f'for f in {files}; do if [ -f "$f" ] && [ -r "$f" ]; then '
            f'printf "PDX:"; head -c {limit + 1} "$f" || exit 44; exit 0; fi; done; printf "NONE"',
        )
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 44:
            return None
        raise
    if result == b"NONE":
        return None
    if not result.startswith(b"PDX:") or not 4 < len(result) <= limit + 4:
        raise ValueError("Read failed or size limit exceeded")
    return result[4:]


def split_image(name, read):
    """Preserve Sony ELF offsets. The final image must match firmware.sha256."""
    count = SPLIT[name]
    meta = read(name + ".mdt", 1024**2)
    if meta is None:
        return None
    if (
        len(meta) < 52 + count * 32
        or meta[:6] != b"\x7fELF\x01\x01"
        or struct.unpack_from("<I", meta, 28)[0] != 52
        or struct.unpack_from("<HH", meta, 42) != (32, count)
    ):
        raise ValueError("Unexpected ELF metadata")
    limit = LIMIT
    image = bytearray()
    for i in range(count):
        pos, _, _, size = struct.unpack_from("<4I", meta, 56 + i * 32)
        if not size:
            continue
        if pos < len(image) or pos + size > limit:
            raise ValueError("Invalid firmware extent")
        if i == 0 and name == "vpu20_4v":
            data = meta[:size]
        else:
            data = read(f"{name}.b{i:02}", size)
        if data is None or len(data) != size:
            raise ValueError("Incomplete firmware")
        image.extend(bytes(pos - len(image)))
        image.extend(data)
    return bytes(image)


def read_firmware(cmd, android, path):
    limit = LIMIT
    if not android:
        return read_first(
            cmd,
            [
                base + path
                for base in (
                    "/usr/lib/firmware/",
                    "/run/pdx-firmware/",
                    "/lib/firmware/",
                )
            ],
            limit,
        )

    def vendor(file, limit=LIMIT):
        return read_first(
            cmd,
            [
                base + file
                for base in (
                    "/vendor/firmware/",
                    "/vendor/firmware_mnt/image/",
                    "/vendor/etc/firmware/",
                    "/vendor/firmware/wlan/qca_cld/",
                    "/vendor/firmware_mnt/image/qca_cld/",
                )
            ],
            limit,
        )

    name = Path(path).name
    # The vendor VPU monolith and Wi-Fi regdb differ from the Linux inputs.
    if name == "vpu20_4v.mbn":
        return split_image("vpu20_4v", vendor)
    if name in {"regdb.bin", "amss.bin", "m3.bin"}:
        return read_first(
            cmd, ["/vendor/firmware_mnt/image/" + name, "/vendor/firmware/" + name]
        )
    if name == "board.bin":
        return read_first(
            cmd, ["/vendor/etc/wifi/bdwlan.elf", "/vendor/firmware/bdwlan.elf"]
        )
    data = vendor(name, limit)
    stem = Path(name).stem
    if data is None and name.endswith(".mbn") and stem in SPLIT:
        return split_image(stem, vendor)
    return data


def collect(cmd, android, include_fw, output):
    info = identify(cmd, android)
    raw = read_first(cmd, ["/proc/config.gz"], 2 * 1024**2)
    out = output / ("android" if android else "linux")
    if include_fw:
        out = out / "bundle"  # Preserve its manifest across a later --build.
    out.mkdir(parents=True, exist_ok=True)
    records = []
    incomplete = []

    def save(name, data):
        dest = out / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.resolve().parent != dest.parent:
            raise ValueError("Symlink in output path")
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
            tmp.write(data)
        os.replace(tmp.name, dest)
        if name != "SHA256SUMS":
            records.append(f"{digest(data)}  {name}\n")

    (out / "SHA256SUMS").unlink(missing_ok=True)
    if info:
        print(info.decode(), end="")
        save("device.txt", info)
    if raw:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            config = stream.read(2 * 1024**2 + 1)
        if len(config) > 2 * 1024**2 or b"CONFIG_ARM64=y" not in config.splitlines():
            raise ValueError("Invalid ARM64 config")
        save("running.config", config)
        config_file = Path(os.environ.get("KERNEL_DIR") or "out/linux-sony-pdx215") / "configs/pdx215.config"
        match = config_file.is_file() and config == config_file.read_bytes()
        print(
            "running.config:",
            "matches PDX215" if match else "comparison only",
        )
    else:
        print("/proc/config.gz not available on this kernel")
    if include_fw:
        for path, sha in firmware():
            try:
                content = read_firmware(cmd, android, path)
                if content is None:
                    incomplete.append(path)
                    print("Unavailable:", path)
                    continue
                if digest(content) != sha:
                    raise ValueError("SHA256 mismatch")
                save("lib/firmware/" + path, content)
                print("Verified:", path)
            except ValueError as exc:
                print("Rejected:", path, exc)
                incomplete.append(path)
    if include_fw and not incomplete:
        for path, content in read_speakers(cmd, android).items():
            save("lib/firmware/" + path, content)
    if records:
        save("SHA256SUMS", "".join(records).encode())
        print(out)
    if incomplete:
        raise ValueError(
            f"{len(incomplete)} firmware files unavailable or rejected. Kernel compilation works without --firmware."
        )
    if not records:
        raise ValueError("No requested files available")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--adb",
        action="store_true",
        help="Android via an authorized ADB connection (default)",
    )
    mode.add_argument(
        "--ssh", metavar="HOST", help="Linux via a known SSH host or alias"
    )
    parser.add_argument("--serial", help="select one ADB device")
    parser.add_argument(
        "--ssh-config", type=Path, help="local OpenSSH client configuration"
    )
    parser.add_argument(
        "--firmware", action="store_true", help="also collect matching runtime firmware"
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="then build Linux using the reviewed PDX215 configuration",
    )
    args = parser.parse_args()
    android = args.ssh is None
    if android:
        if args.ssh_config:
            parser.error("--ssh-config requires --ssh")
        cmd = adb_command(args.serial)
    else:
        if args.serial or not args.ssh or args.ssh.startswith("-"):
            parser.error("invalid SSH host or ADB option")
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=8",
        ]
        if args.ssh_config:
            cmd.extend(["-F", str(args.ssh_config)])
        cmd.append(args.ssh)
    os.umask(0o077)
    collect(cmd, android, args.firmware, HERE.parent / "out/device")
    if args.build:
        sys.stdout.flush()
        env = os.environ.copy()
        env.pop("PDX_CONFIG", None)
        subprocess.run([HERE.parent / "scripts/fetch-kernel.sh", "kernel"], check=True, env=env)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, EOFError, subprocess.SubprocessError) as error:
        sys.exit(f"phone: {error}")
