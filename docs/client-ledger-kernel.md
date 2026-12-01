# Pure ledger foundation

`client/src/parsetrail/core/ledger.py` owns immutable `LedgerAccount`,
`Observation`, `Allocation`, `Posting` and `JournalEntry` inputs plus
`validate_entry`. Validation uses exact integer minor units, typed dates,
explicit account kinds and source allocations; an invalid or unbalanced proposal
cannot become a posted journal. Validation does not infer counterpart accounts,
choose a category, establish missing evidence or grant user confirmation.

The current [profile store](client-unified-store.md) owns SQL persistence,
transaction boundaries, receipts, append-only corrections and admitted reads.
Review and posting services apply the [accounting contract](client-ledger-contract.md)
and [transaction architecture](client-transaction-architecture.md). There is one
authoritative profile, with separate source facts, saved decisions and atomic
journals. `core.ledger` is shared by those services; it is not a second database.

The former isolated `LedgerStore` and shadow-conversion tools are retired. Their
prototype contract remains in Git history:

```text
git show b23c841^:docs/client-ledger-kernel.md
```

That historical implementation is not an importable fallback or a migration
requirement. [Profile lifecycle](client-cutover.md) preserves current schema-37
work through the source cutover and retains schema 34 as the forward migration
baseline. Focused pure validation checks live in `client/tests/test_ledger.py`.
