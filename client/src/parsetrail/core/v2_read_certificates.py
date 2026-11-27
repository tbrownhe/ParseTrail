"""Profile-actor proof for reusing exact read digests across unchanged snapshots.

Only the actor supplies this proof, after pinning and checking the admitted
snapshot. It is not financial write authority. Ordinary standalone store calls
retain transaction-local reuse; writes never receive a cross-snapshot proof.
"""

from contextlib import contextmanager
from contextvars import ContextVar

from parsetrail.core.v2_transactions import owns_transaction

_CERTIFIED_READ = ContextVar("parsetrail_certified_read", default=None)


@contextmanager
def certified_read_scope(connection, identity):
    token = _CERTIFIED_READ.set((id(connection), identity) if identity is not None else None)
    try:
        yield
    finally:
        _CERTIFIED_READ.reset(token)


def certified_read_generation(connection):
    proof = _CERTIFIED_READ.get()
    if proof is not None and proof[0] == id(connection) and owns_transaction(connection):
        return proof[1]
    return None
