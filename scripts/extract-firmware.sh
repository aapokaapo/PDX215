#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Use the same hash allowlist for Android and an existing export.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 -B -m firmware.extract
