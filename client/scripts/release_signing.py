"""Offline release signing-key management without an executable parser runtime.

Passphrases are entered interactively; they are never command-line arguments or
loaded from environment variables. Existing public trust identities are retained.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.release_protocol import load_trusted_release_keys
from parsetrail.core.release_trust import TrustedReleaseKeyStore, key_id_for_public_key

CLIENT_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = CLIENT_ROOT.parent
DEFAULT_TRUST_STORE = CLIENT_ROOT / "src" / "parsetrail" / "assets" / "plugin-release-keys.json"


def _assert_private_key_outside_repository(private_key_path: Path) -> None:
    resolved_key = private_key_path.expanduser().resolve()
    resolved_repository = REPOSITORY_ROOT.resolve()
    try:
        resolved_key.relative_to(resolved_repository)
    except ValueError:
        return
    raise ValueError("The private signing key must be stored outside the repository")


def _atomic_write(path: Path, payload: bytes, *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial_path = path.with_name(f"{path.name}.part")
    try:
        with partial_path.open("xb") as output_file:
            output_file.write(payload)
            output_file.flush()
            os.fsync(output_file.fileno())
        if mode is not None:
            partial_path.chmod(mode)
        partial_path.replace(path)
    finally:
        partial_path.unlink(missing_ok=True)


def _public_key_bytes(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def generate_key(
    private_key_path: Path,
    trust_store_path: Path,
    passphrase: bytes,
) -> str:
    """Generate an encrypted offline key and add only its public half to the client."""
    _assert_private_key_outside_repository(private_key_path)
    if private_key_path.exists():
        raise FileExistsError(f"Private key already exists: {private_key_path}")
    if len(passphrase) < 16:
        raise ValueError("The private-key passphrase must be at least 16 characters")

    private_key = Ed25519PrivateKey.generate()
    raw_public_key = _public_key_bytes(private_key)
    key_id = key_id_for_public_key(raw_public_key)
    encrypted_private_key = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.BestAvailableEncryption(passphrase),
    )

    if trust_store_path.exists():
        try:
            trust_store = TrustedReleaseKeyStore.model_validate_json(trust_store_path.read_bytes())
        except Exception as exc:
            raise ValueError("Existing release trust store is invalid") from exc
        trust_payload = trust_store.model_dump(mode="json")
    else:
        trust_payload = {"schema_version": 1, "keys": []}
    if any(key.get("key_id") == key_id for key in trust_payload["keys"]):
        raise ValueError(f"Public key {key_id} is already trusted")
    trust_payload["keys"].append(
        {
            "key_id": key_id,
            "public_key": base64.b64encode(raw_public_key).decode("ascii"),
        }
    )
    trust_payload["keys"].sort(key=lambda key: key["key_id"])
    encoded_trust_store = json.dumps(trust_payload, indent=2, sort_keys=True).encode("utf-8") + b"\n"

    _atomic_write(private_key_path, encrypted_private_key, mode=0o600)
    try:
        _atomic_write(trust_store_path, encoded_trust_store)
        load_trusted_release_keys(trust_store_path)
    except Exception:
        private_key_path.unlink(missing_ok=True)
        raise
    return key_id


def load_private_key(private_key_path: Path, passphrase: bytes) -> Ed25519PrivateKey:
    _assert_private_key_outside_repository(private_key_path)
    payload = private_key_path.read_bytes()
    if b"BEGIN ENCRYPTED PRIVATE KEY" not in payload:
        raise ValueError("Refusing an unencrypted release signing key")
    loaded_key = serialization.load_pem_private_key(payload, password=passphrase)
    if not isinstance(loaded_key, Ed25519PrivateKey):
        raise TypeError("Release signing key must be Ed25519")
    return loaded_key


def _default_release_sequence() -> int:
    return int(datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate-key", help="create an encrypted offline key and add its public key")
    generate.add_argument("--private-key", type=Path, required=True)
    generate.add_argument("--trust-store", type=Path, default=DEFAULT_TRUST_STORE)
    check = commands.add_parser("check-trust-store", help="validate installed public release keys")
    check.add_argument("--trust-store", type=Path, default=DEFAULT_TRUST_STORE)
    args = parser.parse_args()
    try:
        if args.command == "generate-key":
            passphrase = getpass.getpass("Release signing-key passphrase: ")
            if passphrase != getpass.getpass("Confirm passphrase: "):
                raise ValueError("Passphrases do not match")
            key_id = generate_key(args.private_key, args.trust_store, passphrase.encode("utf-8"))
            print(f"Generated offline signing key {key_id}")
            print(f"Private key: {args.private_key.expanduser().resolve()}")
            print(f"Public trust store: {args.trust_store.resolve()}")
        else:
            keys = load_trusted_release_keys(args.trust_store)
            print(f"Release trust store contains {len(keys)} public key(s)")
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
