# Tangible valuation history and explicit corrections

Date: 2026-12-05. Branch: `feature/client-financial-insights`. Client only.
Authorization: owner approved Add / Correct / Withdraw valuation history after a
misdated November 30 observation could not be replaced by moving its date backward.
Implementation: planned.
Automated/native verification: pending.
Design review: independent journey review in progress before GUI implementation.
Independent integrity and fresh discovery: pending.
Owner acceptance: not yet performed. Release/live-profile mutation: not included.

## Scope and decisions

Existing `TangibleAssetValues` records and all hashes, journals, purchase/gift proof
and source evidence remain intact. A preserving forward migration from schema44
adds explicit observation correction/withdrawal relationships. No reset, copy of
the daily profile, legacy alias, attachments or general evidence store.

- **Add valuation** records another independent dated observation.
- **Correct selected valuation** replaces its amount, effective date, annual rate
  or note while retaining the original in history. Moving backward or forward in
  date must retire the selected old point, not leave it winning current estimates.
- **Withdraw selected valuation** excludes a mistaken point without a replacement.
- Stable observation identity and immutable revisions distinguish correction time
  from valuation date. Stale selected revisions refuse atomically. History makes
  active, corrected, withdrawn and provenance restrictions discoverable.
- Routine projections use the latest eligible active observation on or before the
  requested date, then its explicit signed annual rate. No future observation is
  used to fill earlier unknowns. Corrections update affected historical estimates;
  no journals, acquisition cost or ownership cutoff changes. Superseded/withdrawn
  gift-origin points and purchase-return review qualifications remain authoritative.
- Show observations beyond the current as-of date and for disposed assets in the
  management history; that discoverability does not include them in net worth.
- Observed annualized change between two distinct active positive observations can
  be shown as a labeled comparison, never silently adopted as projection policy.
  Any application requires an explicit user choice and ordinary saved revision.

The owner confirmed the normal source-running app is closed before runtime edits.
Use synthetic, isolated profiles/catalogs and every preferences scope. Do not read
or mutate the daily profile or originals. Root owns integration/docs/export; ledger
owns all other core/schema/headless tests; desktop owns GUI and GUI tests; UI/UX
reviews journey and implemented screens; integrity independently reviews material
financial/persistence changes. Specialists do not recurse or commit.

## Cohesive chunks and gates

1. **Preserving observation history:** additive schema45, immutable correction/
   withdrawal assertions, typed snapshot and atomic guarded mutations. Update all
   valuation consumers, admission/audit, command registry, frozen export and source/
   purchase/gift dependencies together. Test backward-date correction, multiple
   observations, same-date rules, withdrawal, stale refusal, old44 preservation,
   rollback, reopen/backup and unchanged journals/ownership/unknown qualifications.
2. **Explicit desktop journey:** selected-asset history with readable dates,
   values, rates, notes/status and clear separate actions. Distinguish add/correct
   drafts, preview affected old/new values, confirm withdrawal and preserve choices
   on refusal. Discover old future-dated values even after disposal. Worker-owned
   SQL, generation/revision checks, explicit selection and lifetime cleanup.
3. **Integrated verification and closeout:** actual native 900/1280 layouts, long/
   empty histories, unknown rates, correction/withdrawal/cancel/reopen and repeated
   close with pending work. Independent integrity plus fresh uncoached screenshot
   discovery on a synthetic misdated bicycle. Audit final saved fixture read-only;
   record raw process exits. Update current contracts, roadmap and selected TODO.

Commit this document plan before runtime edits, then logical hunks gated by focused
checks. Record actual platform and owner/release limits separately.

## Result and verification

Pending implementation. Existing bug confirmed from `TangibleAssets._edit_saved_value`
loading an old point without a correction identity, then `origination.set_value`
inserting another dated point; latest-effective-date selection keeps the erroneous
recent point authoritative. No private data was needed for diagnosis.
