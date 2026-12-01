"""Mandatory compact authored draft history for every financial writer.

Chronological predecessor follows the last appended version. The current head
is a separate financial projection and can point to an earlier active posting.
No generic import/readiness blocker is copied into authored history.
"""

_CLAIM_TABLES = frozenset({"JournalAllocations", "LoanSourceUses", "LoanOriginationSourceUses"})


def claim_trigger_sql(table: str) -> str:
    if table not in _CLAIM_TABLES:
        raise ValueError("invalid_source_claim_table")
    return f"""
CREATE TRIGGER materialize_draft_{table} AFTER INSERT ON {table} BEGIN
    INSERT OR IGNORE INTO DraftVersions(key,draft_id,version_ordinal,prior_version_id,action,reason,entry_id)
        SELECT 'journal:v2:'||j.key||':'||lower(hex(d.key)),d.draft_id,
            (SELECT COALESCE(MAX(v.version_ordinal),-1)+1 FROM DraftVersions v WHERE v.draft_id=d.draft_id),
            (SELECT v.version_id FROM DraftVersions v WHERE v.draft_id=d.draft_id ORDER BY v.version_ordinal DESC LIMIT 1),
            'posted',f.reason,NEW.entry_id
        FROM DraftTransactions d JOIN JournalEntries j ON j.entry_id=NEW.entry_id
        JOIN JournalEntryFacts f ON f.entry_id=j.entry_id WHERE d.row_id=NEW.row_id;
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM DraftTransactions d JOIN DraftVersions v
            ON v.key='journal:v2:'||(SELECT key FROM JournalEntries WHERE entry_id=NEW.entry_id)||':'||lower(hex(d.key))
        JOIN DraftSourceClaims c ON c.version_id=v.version_id AND c.row_id=NEW.row_id
        WHERE d.row_id=NEW.row_id AND (c.claim_role<>'monetary' OR c.amount_minor<>NEW.amount_minor)
    ) THEN RAISE(ABORT,'draft_source_claim_changed') END;
    INSERT OR IGNORE INTO DraftEffects
        SELECT v.version_id,p.posting_ordinal,'posting',p.account_id,p.amount_minor,a.currency,f.posting_date,'posting_date'
        FROM DraftTransactions d JOIN JournalEntries j ON j.entry_id=NEW.entry_id
        JOIN DraftVersions v ON v.key='journal:v2:'||j.key||':'||lower(hex(d.key))
        JOIN JournalPostings p ON p.entry_id=NEW.entry_id JOIN Accounts a ON a.id=p.account_id
        JOIN JournalEntryFacts f ON f.entry_id=NEW.entry_id WHERE d.row_id=NEW.row_id;
    INSERT OR IGNORE INTO DraftSourceClaims
        SELECT v.version_id,NEW.row_id,'monetary',NEW.amount_minor
        FROM DraftTransactions d JOIN JournalEntries j ON j.entry_id=NEW.entry_id
        JOIN DraftVersions v ON v.key='journal:v2:'||j.key||':'||lower(hex(d.key)) WHERE d.row_id=NEW.row_id;
    INSERT OR IGNORE INTO DraftJournalLinks
        SELECT NEW.entry_id,d.draft_id,v.version_id
        FROM DraftTransactions d JOIN JournalEntries j ON j.entry_id=NEW.entry_id
        JOIN DraftVersions v ON v.key='journal:v2:'||j.key||':'||lower(hex(d.key)) WHERE d.row_id=NEW.row_id;
    UPDATE DraftHeads SET version_id=(
        SELECT v.version_id FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id
        JOIN JournalEntries j ON j.entry_id=NEW.entry_id
        WHERE d.draft_id=DraftHeads.draft_id AND v.key='journal:v2:'||j.key||':'||lower(hex(d.key)))
        WHERE draft_id IN (SELECT draft_id FROM DraftTransactions WHERE row_id=NEW.row_id);
END;
"""


DRAFT_SQL = """
CREATE TRIGGER materialize_draft_inactive AFTER UPDATE OF active ON CurrentJournalEntries
WHEN OLD.active=1 AND NEW.active=0 BEGIN
    INSERT INTO DraftVersions(key,draft_id,version_ordinal,prior_version_id,action,reason,entry_id)
        SELECT 'inactive:v2:'||j.key||':'||lower(hex(d.key)),d.draft_id,
            (SELECT COALESCE(MAX(v.version_ordinal),-1)+1 FROM DraftVersions v WHERE v.draft_id=d.draft_id),
            (SELECT v.version_id FROM DraftVersions v WHERE v.draft_id=d.draft_id ORDER BY v.version_ordinal DESC LIMIT 1),
            'withdrawn',COALESCE((SELECT reason FROM JournalRetirements WHERE original_id=NEW.entry_id),
                                (SELECT reason FROM JournalCorrections WHERE original_id=NEW.entry_id),''),NEW.entry_id
        FROM DraftJournalLinks l JOIN DraftTransactions d ON d.draft_id=l.draft_id
        JOIN JournalEntries j ON j.entry_id=NEW.entry_id WHERE l.entry_id=NEW.entry_id;
    UPDATE DraftHeads SET version_id=COALESCE(
        (SELECT l.version_id FROM DraftJournalLinks l JOIN CurrentJournalEntries c ON c.entry_id=l.entry_id
            JOIN JournalEntryFacts j ON j.entry_id=l.entry_id
            WHERE l.draft_id=DraftHeads.draft_id AND c.active=1 ORDER BY j.sequence DESC LIMIT 1),
        (SELECT v.version_id FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id
            JOIN JournalEntries j ON j.entry_id=NEW.entry_id WHERE d.draft_id=DraftHeads.draft_id
            AND v.key='inactive:v2:'||j.key||':'||lower(hex(d.key))))
        WHERE draft_id IN (SELECT draft_id FROM DraftJournalLinks WHERE entry_id=NEW.entry_id);
END;
CREATE TRIGGER materialize_draft_zero AFTER INSERT ON ZeroAmountReviews BEGIN
    SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM SourceObservations o WHERE o.row_id=NEW.row_id AND o.amount_minor=0)
        THEN RAISE(ABORT,'zero_review_source_invalid') END;
    INSERT INTO DraftVersions(key,draft_id,version_ordinal,prior_version_id,action,reason,entry_id)
        SELECT 'zero:v2:'||lower(hex(NEW.record_sha256))||':'||lower(hex(d.key)),d.draft_id,
            (SELECT COALESCE(MAX(v.version_ordinal),-1)+1 FROM DraftVersions v WHERE v.draft_id=d.draft_id),
            (SELECT v.version_id FROM DraftVersions v WHERE v.draft_id=d.draft_id ORDER BY v.version_ordinal DESC LIMIT 1),
            CASE WHEN NEW.action='reviewed' THEN 'zero_reviewed' ELSE 'zero_withdrawn' END,NEW.reason,NULL
        FROM DraftTransactions d WHERE d.row_id=NEW.row_id;
    INSERT INTO DraftSourceClaims
        SELECT v.version_id,NEW.row_id,'supporting',NULL FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id
        WHERE d.row_id=NEW.row_id AND v.key='zero:v2:'||lower(hex(NEW.record_sha256))||':'||lower(hex(d.key));
    UPDATE DraftHeads SET version_id=(SELECT v.version_id FROM DraftVersions v JOIN DraftTransactions d ON d.draft_id=v.draft_id
        WHERE d.draft_id=DraftHeads.draft_id AND v.key='zero:v2:'||lower(hex(NEW.record_sha256))||':'||lower(hex(d.key)))
        WHERE draft_id IN (SELECT draft_id FROM DraftTransactions WHERE row_id=NEW.row_id);
END;
"""


SQL = DRAFT_SQL + "".join(claim_trigger_sql(table) for table in sorted(_CLAIM_TABLES))
