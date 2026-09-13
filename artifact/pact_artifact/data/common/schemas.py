"""Stable schema helper surface for data modules.

Dataset-specific schemas remain owned by their source modules; this module is
intentionally small so the reorganization does not alter existing schemas.
"""

from . import base_manifest, require_fields

__all__ = ["base_manifest", "require_fields"]
