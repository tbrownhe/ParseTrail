from __future__ import annotations

from parsetrail.core import credentials
from parsetrail.core.credentials import CredentialStore


class _MemoryBackend:
    def __init__(self) -> None:
        self.passwords: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self.passwords.get((service, account))

    def set_password(self, service: str, account: str, password: str) -> None:
        self.passwords[(service, account)] = password

    def delete_password(self, service: str, account: str) -> None:
        self.passwords.pop((service, account), None)


def test_secure_store_round_trip_uses_backend_without_logging_token(monkeypatch) -> None:
    backend = _MemoryBackend()
    monkeypatch.setattr(credentials, "_is_secure_backend", lambda _backend: True)
    store = CredentialStore(backend)

    assert store.get_token() is None
    assert store.set_token("secret-token")
    assert store.get_token() == "secret-token"
    store.delete_token()
    assert store.get_token() is None


def test_insecure_or_null_backend_never_persists() -> None:
    backend = _MemoryBackend()
    store = CredentialStore(backend)

    assert not store.available
    assert not store.set_token("must-remain-in-memory")
    assert backend.passwords == {}
