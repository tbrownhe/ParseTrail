"""Shared installer release primitives, independent of executable parsers.

The key identifier spelling is an existing public trust protocol identity.
"""

from __future__ import annotations

import re
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from parsetrail.core.release_trust import load_release_public_keys

ED25519_SIGNATURE_BYTES = 64
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
KEY_ID_PATTERN = re.compile(r"^plugin-ed25519-[0-9a-f]{32}$")


def load_trusted_release_keys(path: Path | None = None) -> dict[str, Ed25519PublicKey]:
    """Load installed public release keys without importing executable parsers."""
    return {key_id: Ed25519PublicKey.from_public_bytes(raw) for key_id, raw in load_release_public_keys(path).items()}
