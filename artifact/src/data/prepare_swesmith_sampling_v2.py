"""Compatibility wrapper for the retained legacy preparation audit."""
from .legacy.prepare_swesmith_sampling_v2 import *
if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2))
