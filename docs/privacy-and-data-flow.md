# Privacy and data flow

This document describes the data the current code can observe and persist. It is
an engineering inventory, not a claim that encryption eliminates every risk.

## 1. Local finance boundary

Ordinary supported CSV/PDF imports are opened locally through the finite signed
parser catalog. The SQLite profile retains original bytes, exact extracted
facts, account identities, durable unposted candidates, reviewed decisions,
journals, categories, budgets and tags. Account assignment and financial review
remain separate from source capture. The isolated XLSX decoder has synthetic
coverage but is not admitted to the workspace import path.

The following local data is not encrypted by ParseTrail:

- the SQLite profile, including embedded originals and authored financial work;
- user-created backups, migration recovery copies and restored profiles;
- the separate managed Originals collection and selected intake files;
- exported reports and diagnostic artifacts;
- profile-settings.json, app/machine settings, recent-profile/window state,
  view/layout sidecars and local paths;
- installed signed catalogs, their public trust configuration and installer files.

Named profile folders retain the database, profile settings and Originals.
App configuration holds app-wide preferences and explicitly provisioned public
trust; local app data holds machine settings, installed parsers and separate
recent-profile/window state. Verified explicit adoption relocates configuration
without changing financial data. Public trust is never discovered from profile
folders automatically. Normal source startup uses explicit options or the
New/Open/Restore/recent-profile chooser;
it needs no root `.env`, account login or service connection. The maintained
desktop's server login/contribution interface remains deferred. Existing OS
credential-service identities remain unchanged by source renaming.

Device encryption, operating-system access controls, filesystem permissions,
swap/crash-dump policy and backup encryption protect the local storage boundary.
No ordinary finance data or local analysis is sent to the service.

### Managed Originals

On Windows, confirmed successful imports publish and verify a managed copy
before removing the selected intake file. Exact duplicates are removed only
after verification; failed/skipped inputs remain in place. Managed files have
readable institution/year names and a hash suffix. They are ordinary unencrypted
financial documents. Location/scope settings are in a profile-adjacent
`.import-settings.json`, outside financial posting receipts. There is no automatic
folder watcher or cleanup journal.

A filesystem failure after import persistence is reported separately as pending
filing, with the intake retained where safe cleanup is unavailable. Safe filing
is currently Windows-only; other platforms retain inputs with explicit pending
outcomes. Profile backups retain embedded originals. Preserve the separate
filesystem collection independently if its names/layout are also required.

<a id="v2-retained-original-preview"></a>

### Retained-original viewing

**Open original** verifies retained bytes and opens a built-in read-only PDF/CSV
viewer. The PDF device is an in-memory Qt buffer. Ordinary preview creates no
source temporary file, launches no external application and does not depend on
the original intake path. PDF passwords are session-only and cleared when the
viewer closes. CSV strings remain original strings with explicit decoding and
display-limit qualifications. Closing releases the source buffer, rendered
document and copied text; ordinary memory/swap/crash-dump risks remain.

**See in original document** resolves selected retained SQL provenance before
reading the original. It does not reparse all sources. Separate read-only
windows belong to the profile session, reuse the same source window and limit
open documents to four. Profile changes and shutdown cancel reads and close
them. Multiple supporting locations remain explicit. Pre-import navigation
verifies selected bytes against the captured digest.

The same component can appear beside account assignment before import, and
inside Documents and Accounts. Only the active page loads its selection;
selection/profile changes cancel stale reads and release the previous viewer.
Account filtering narrows the source list while preview still shows the complete
original, including other printed accounts. File switches detach PDF/search
consumers before closing their document and releasing its buffer. GUI-thread
ownership and explicit cancellation/cleanup apply to both embedded and separate
hosts.

An explicit internal external-viewer adapter remains available. When invoked,
it creates private randomized temporary copies, retains successful copies for
its session and retries locked-file cleanup in owned inactive sessions older
than 24 hours. The ordinary UI uses the memory-backed viewer. Explicitly saving
an original recovery copy creates a permanent file at the selected path. These
local preview/recovery actions do not use the contribution service.

## 2. Encrypted statement-contribution boundary

The service's explicit contribution protocol is separate from normal import.
A contributing interface must obtain file selection, bounded metadata and upload
confirmation before sending statement bytes. The maintained desktop currently
defers that interface; retired desktop menu paths are not available commands.
The backend contribution endpoint and its encryption/storage boundaries remain.

For a client using that protocol, the transfer and storage sequence is:

1. The client reads the selected file into memory and generates a unique Fernet
   key.
2. It encrypts the statement in memory, encrypts the Fernet key with the server's
   active RSA public key using OAEP/SHA-256, and sends both over HTTPS.
3. The API authenticates the account, validates bounded metadata and sizes, and
   decrypts the submission key and statement in process memory.
4. The API immediately encrypts the plaintext with AES-GCM under `MASTER_KEY`.
   Only the new ciphertext is written to a same-directory `.tmp` file and
   atomically renamed to a generated `.enc` filename.
5. PostgreSQL records the AES-GCM IV and authentication tag plus the plaintext
   operational metadata listed below. If the database insert fails, the ciphertext
   file is removed.

The contribution protocol and retained server decryption utilities create no
plaintext statement file. Plaintext can still exist in process memory and may be
captured by a compromised process, debugger, swap, hibernation image, or crash
dump.

### Plaintext contribution metadata

PostgreSQL stores:

- generated ciphertext filename;
- user-supplied original filename, institution, frequency, and comments as JSON;
- contributing user ID (or `NULL` after that account record is deleted);
- client IP address, user agent, server timestamp, and parser-development status;
- AES-GCM IV and authentication tag, which are not secret keys.

The service also writes bounded operational logs. The statement log includes IP
and user ID; web-server/proxy logs can include IP, method, path, status, user
agent, and timing. Operators should treat all logs and PostgreSQL backups as
confidential.

### What server-side encryption does and does not do

Envelope encryption helps when ciphertext storage or an offline backup is copied
without the active master key and submission-key material. It does not protect a
statement from a live backend compromise that can read the ciphertext and keys,
from an authorized operator using the decryption devtool, or from compromise of
the operator workstation while plaintext is being parsed. HTTPS remains required
even though the client also encrypts the statement payload.

The RSA submission keyring and AES master key are independent of the offline
Ed25519 artifact-signing key. Losing one does not grant the powers of another.

## 3. Public account and artifact boundary

The public PostgreSQL database stores these plaintext or one-way-derived values:

- account email, pending email, optional full name, active/admin flags, UUID,
  password hash, and token/reset/verification version counters;
- plugin downloads: plugin filename, IP, user agent, timestamp, and user ID;
- client downloads: platform, version, IP, user agent, and timestamp;
- statement public-key requests: key generation ID, IP, user agent, and timestamp;
- historical model-download audit rows with filename, IP, user agent, timestamp,
  and optional user ID;
- the statement-contribution metadata described above.

Artifact manifests, signatures and installers are public files. Existing hosted
compiled-parser artifacts remain service assets; the maintained desktop uses
finite catalog definitions. API and reverse-proxy logs may duplicate request metadata. If Sentry is
enabled, request bodies, cookies, authorization headers, forwarded IP headers,
local variables, tracing, default PII, and log breadcrumbs are explicitly
excluded; event type, stack, route, and scrubbed request context may still leave
the host.

The service does **not** receive the desktop SQLite database, local categories,
budgets, models, reports, ordinary statement archives, or transactions except
when those facts are present inside a statement the user explicitly contributes.

Account deletion currently deletes the account row. Foreign-key-linked download
and contribution audit rows are retained with a null user ID, and encrypted
contribution files are not automatically erased. Backups and logs can also retain
historical data. This behavior must be considered before making an erasure promise.

## Artifact signature boundary

Offline Ed25519 keys sign exact catalog or installer-manifest bytes. Hosting and
CI receive public release files and detached signatures, not private signing
keys. The maintained client checks signed catalog snapshots, embedded definition
hashes, strict admitted engine/schema operations and release-sequence/rollback
rules before activation. Installer verification checks target compatibility,
safe filenames, bounded sizes and exact SHA-256 digests under its release contract.

Source startup defaults to bundled public trust. `--catalog-trust PATH` explicitly
loads an existing public-key JSON file through the strict loader for both chooser
and explicit-profile startup. Missing, malformed, empty, duplicate or mismatched
keys are refused; external selection does not bypass signatures or sequence
checks. It requires no private signing key, tracked asset override or root `.env`.

Signatures detect unauthorized artifact modification. They do not encrypt
public artifacts, certify parser correctness or establish OS publisher identity.
Windows Authenticode and Apple notarization retain their separate release scope.
The RSA submission keyring, AES master key and offline artifact-signing keys are
independent authorities.

## Backups and deletion

A profile backup includes the embedded originals and authored profile data.
Preserve separate catalog/trust, preferences, import/view sidecars and filesystem
Originals as well for complete configuration and collection recovery. Restore
writes a separate profile according to the [lifecycle contract](client-cutover.md).
A complete server recovery needs PostgreSQL, encrypted statement/artifact storage,
the RSA submission-key volume, and separately protected master-key configuration.
The offline Ed25519 private key is not a server recovery secret and must never be
copied to the server.

Restore procedures are security controls only when they are rehearsed. See the
[PostgreSQL upgrade/restore runbook](postgresql-17-upgrade.md),
[deployment runbook](../deployment.md), and
[release/incident runbook](release-and-incident-response.md).
