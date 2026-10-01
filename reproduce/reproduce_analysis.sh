#!/usr/bin/env sh
set -eu
if [ "$#" -lt 2 ]; then
  echo "usage: $0 PACKAGE_ROOT OUTPUT_ROOT [SOURCE_ROOT]" >&2
  exit 4
fi
source_root=${3:-"$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"}
exec uv run python "$(dirname "$0")/reproduce_analysis.py" --package-root "$1" --output-root "$2" --source-root "$source_root"
