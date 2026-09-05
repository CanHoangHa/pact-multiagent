"""Compatibility wrapper for the retained legacy sampling audit."""
from .legacy.audit_swesmith_sampling_inputs import *
if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2))
