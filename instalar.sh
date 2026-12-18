#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
exec /usr/bin/python3 -B instalar.py "$@"
