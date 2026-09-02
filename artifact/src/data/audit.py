"""Stable audit entry point with support for large TravisTorrent CSV fields."""

from __future__ import annotations

import csv
import sys

from .audit_raw import main


if __name__ == "__main__":
    csv.field_size_limit(min(sys.maxsize, 16 * 1024 * 1024))
    main()

