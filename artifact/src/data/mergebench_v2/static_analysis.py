from __future__ import annotations

SUPPORTED_LANGUAGES = frozenset({"c","cpp","csharp","go","java","javascript","php","python","ruby","rust","typescript"})

def require_supported_language(language: str) -> None:
    if language not in SUPPORTED_LANGUAGES: raise ValueError("AST_UNSUPPORTED")

def validate_resources(rows: list[dict]) -> None:
    ids = set()
    for row in rows:
        if row["resource_id"] in ids: raise ValueError("G5 duplicate resource_id")
        if row["resource_type"] not in {"FILE","SYMBOL","TEST"}: raise ValueError("G5 unsupported resource type")
        if not row.get("snapshot_commit"): raise ValueError("G5 missing source snapshot")
        ids.add(row["resource_id"])

