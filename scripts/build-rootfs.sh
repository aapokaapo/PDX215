#!/usr/bin/env bash
# Build the optional mkosi base without accessing any device.
set -euo pipefail
cd "$(dirname "$0")/.."
case ${1:-build} in
    summary|build) exec mkosi "${1:-build}" ;;
    *) echo "Usage: $0 [summary|build]" >&2; exit 2 ;;
esac
