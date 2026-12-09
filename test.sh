#!/usr/bin/env bash
set -euo pipefail

# Ensure uv uses a cache directory inside the project so sandboxed environments can access it.
export UV_CACHE_DIR="${UV_CACHE_DIR:-$(pwd)/.uv-cache}"

uv run pytest "$@"
