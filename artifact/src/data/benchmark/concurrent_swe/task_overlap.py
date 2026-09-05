"""Task-Overlap Graph H primitives.

The implementation remains in ``build`` for behavior preservation; these
named exports establish the new ownership boundary without duplicating logic.
"""

from .build import build_overlap, density, normalize_files

__all__ = ["build_overlap", "density", "normalize_files"]
