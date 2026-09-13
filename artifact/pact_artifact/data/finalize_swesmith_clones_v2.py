"""Compatibility wrapper for the retained legacy clone finalizer."""
from .legacy.finalize_swesmith_clones_v2 import *
if __name__ == "__main__":
    import argparse, json
    from pathlib import Path
    p = argparse.ArgumentParser(); p.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    print(json.dumps(finalize(p.parse_args().root), indent=2))
