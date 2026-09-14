"""Compatibility wrapper for :mod:`benchmark.concurrent_swe.build`."""
from .benchmark.concurrent_swe.build import *
if __name__ == "__main__":
    import json
    from pathlib import Path
    print(json.dumps(run(Path(__file__).resolve().parents[2]), indent=2))
