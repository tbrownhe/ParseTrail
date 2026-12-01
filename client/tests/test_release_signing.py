"""Public synthetic checks for the shared offline signing boundary."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.client_manifest import (
    ClientInstallerArtifact,
    ClientManifest,
    ClientSignatureError,
    serialize_client_manifest,
    verify_client_manifest,
)
from parsetrail.core.release_protocol import load_trusted_release_keys
from parsetrail.core.release_trust import ReleaseTrustError, key_id_for_public_key

from scripts import release_signing


def test_installer_protocol_retains_exact_bytes_signature_and_key_identity() -> None:
    # This deliberately public synthetic seed is unrelated to release authority.
    private = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    key_id = key_id_for_public_key(public)
    assert key_id == "plugin-ed25519-56475aa75463474c0285df5dbf2bcab7"
    manifest = ClientManifest(
        release_sequence=42,
        published_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        key_id=key_id,
        artifacts=(
            ClientInstallerArtifact(
                filename="parsetrail_1.2.3_windows-x86_64_setup.exe",
                version="1.2.3",
                platform="windows-x86_64",
                architecture="x86_64",
                size=9,
                sha256=hashlib.sha256(b"installer").hexdigest(),
            ),
        ),
    )
    encoded = serialize_client_manifest(manifest)
    assert encoded == (
        b'{"artifacts":[{"architecture":"x86_64","artifact_type":"client_installer",'
        b'"filename":"parsetrail_1.2.3_windows-x86_64_setup.exe","platform":"windows-x86_64",'
        b'"sha256":"9c0d294c05fc1d88d698034609bb81c0c69196327594e4c69d2915c80fd9850c",'
        b'"size":9,"version":"1.2.3"}],"key_id":"plugin-ed25519-56475aa75463474c0285df5dbf2bcab7",'
        b'"published_at":"2026-11-30T00:00:00Z","release_sequence":42,"schema_version":2}\n'
    )
    signature = private.sign(encoded)
    assert signature.hex() == (
        "5c28bc16cd6208bacf21a6c203e4324730ee251d005225e8537d69fd6f13653445"
        "84ed101e6c050c75a6a7e7ca66b1fc32d3c03d151bca003b77c32f1504390b"
    )
    assert verify_client_manifest(encoded, signature, {key_id: private.public_key()}).manifest == manifest
    with pytest.raises(ClientSignatureError, match="signature is invalid"):
        verify_client_manifest(encoded + b" ", signature, {key_id: private.public_key()})
    with pytest.raises(ClientSignatureError, match="unknown signing key"):
        verify_client_manifest(encoded, signature, {})


def test_shared_signer_retains_encryption_public_trust_and_key_guards(tmp_path: Path) -> None:
    key_path = tmp_path / "offline" / "key.pem"
    trust_path = tmp_path / "public-keys.json"
    passphrase = b"public synthetic test passphrase"
    key_id = release_signing.generate_key(key_path, trust_path, passphrase)
    assert b"BEGIN ENCRYPTED PRIVATE KEY" in key_path.read_bytes()
    private = release_signing.load_private_key(key_path, passphrase)
    keys = load_trusted_release_keys(trust_path)
    assert keys[key_id].public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw) == (
        release_signing._public_key_bytes(private)
    )
    with pytest.raises(ValueError):
        release_signing.load_private_key(key_path, b"wrong passphrase")
    with pytest.raises(FileExistsError):
        release_signing.generate_key(key_path, trust_path, passphrase)
    with pytest.raises(ValueError, match="at least 16"):
        release_signing.generate_key(tmp_path / "short.pem", trust_path, b"short")
    with pytest.raises(ValueError, match="outside the repository"):
        release_signing.load_private_key(release_signing.REPOSITORY_ROOT / "never-created.pem", passphrase)


def test_release_public_loader_refuses_empty_invalid_and_missing_trust(tmp_path: Path) -> None:
    trust_path = tmp_path / "public-keys.json"
    for payload in (b'{"schema_version":1,"keys":[]}', b"{}", b"not json"):
        trust_path.write_bytes(payload)
        with pytest.raises(ReleaseTrustError):
            load_trusted_release_keys(trust_path)
    with pytest.raises(ReleaseTrustError):
        load_trusted_release_keys(tmp_path / "missing.json")


def test_installer_and_resource_imports_do_not_load_retired_runtime() -> None:
    script = """
import importlib.abc
import sys
class RefuseRetired(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {
            'parsetrail.core.plugin_manifest', 'parsetrail.core.plugin_loader',
            'parsetrail.core.interfaces', 'parsetrail.core.utils', 'scripts.plugin_release',
        }:
            raise AssertionError('retired runtime import: ' + fullname)
sys.meta_path.insert(0, RefuseRetired())
import parsetrail.core.build_metadata
import parsetrail.core.client_manifest
import parsetrail.core.client_store
import scripts.client_release
import scripts.release_signing
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
