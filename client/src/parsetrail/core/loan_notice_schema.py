"""Append-only review of finite reported-zero loan notices, without journal effects."""

SQL = """
CREATE TABLE LoanNoticeReviews (
    revision_id INTEGER PRIMARY KEY,
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),
    extraction_id INTEGER NOT NULL REFERENCES SourceExtractions(id),
    account_id INTEGER NOT NULL REFERENCES Accounts(id),
    prior_revision_id INTEGER UNIQUE REFERENCES LoanNoticeReviews(revision_id),
    action TEXT NOT NULL CHECK(action IN ('reviewed','reopened')),
    reason TEXT NOT NULL CHECK(length(reason)>0 AND length(reason)<=500),
    request_basis BLOB NOT NULL CHECK(typeof(request_basis)='blob' AND length(request_basis)=32),
    record_sha256 BLOB NOT NULL CHECK(typeof(record_sha256)='blob' AND length(record_sha256)=32),
    created_at TEXT NOT NULL,
    UNIQUE(revision_id,row_id),
    FOREIGN KEY(row_id,extraction_id) REFERENCES SourceObservations(row_id,extraction_id),
    FOREIGN KEY(prior_revision_id,row_id) REFERENCES LoanNoticeReviews(revision_id,row_id)
);
CREATE UNIQUE INDEX loan_notice_first_review ON LoanNoticeReviews(row_id) WHERE prior_revision_id IS NULL;
CREATE INDEX loan_notice_row_revision ON LoanNoticeReviews(row_id,revision_id DESC);
CREATE INDEX loan_notice_account ON LoanNoticeReviews(account_id,revision_id);
"""

TABLES = frozenset({"LoanNoticeReviews"})
