#!/usr/bin/env sh
set -eu
if [ "$#" -lt 1 ]; then
  echo "usage: $0 PACKAGE_ROOT [intake|final] [REPORT]" >&2
  exit 4
fi
package_root=$1
phase=${2:-final}
if [ "$#" -ge 3 ]; then
  exec uv run python "$(dirname "$0")/verify_package.py" --package-root "$package_root" --phase "$phase" --report "$3"
fi
exec uv run python "$(dirname "$0")/verify_package.py" --package-root "$package_root" --phase "$phase"
