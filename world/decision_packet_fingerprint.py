"""Canonical decision-packet fingerprints shared by writes and read projections."""

import hashlib
import json


def _decision_packet_fingerprint(packet):
    """Fingerprint decision-relevant packet content, ignoring its generated request id."""
    normalized = {key: value for key, value in packet.items() if key != "request_id"}
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
