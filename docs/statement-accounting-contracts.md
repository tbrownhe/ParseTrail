# Retired statement accounting declarations

The former executable-parser `ACCOUNTING_CONTRACT` specification is retired
with that application. It is available in Git history:

```bash
git show b23c841^:docs/statement-accounting-contracts.md
```

This reference does not provide a runtime, import alias or compatibility adapter.
Current statement definitions and source provenance follow the
[finite parser/evidence contract](client-parsing.md). Reviewed interpretations,
transfers and journal posting follow the [ledger contract](client-ledger-contract.md)
and [single-store contract](client-unified-store.md). Source extraction remains
separate from authorization to post financial entries.
