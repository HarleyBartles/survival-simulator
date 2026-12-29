"""Canonical JSON fingerprints shared by v3 presentation and belief state."""

import hashlib
import json


def canonical_json_digest(value: object) -> str:
    """Hash sorted, compact, UTF-8 JSON while retaining every supplied key."""
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
