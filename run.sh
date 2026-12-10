#!/usr/bin/env bash
# Launch somaari-plan as a standalone desktop window (default), --web, or --server.
set -euo pipefail
cd "$(dirname "$0")"
if [ "${1:-}" = "--server" ]; then
  shift
  exec .venv/bin/somaari-plan "$@"
fi
exec .venv/bin/somaari-plan --desktop "$@"
