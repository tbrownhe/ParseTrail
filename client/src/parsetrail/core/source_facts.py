"""Public relational source-evidence API for the compact profile format.

Ordinary consumers read focused immutable SQL DTOs. Complete model construction
is restricted to admission, explicit selected inspection and independent audit.
No retained JSON extraction or original-byte parsing is used by these readers.
"""

from parsetrail.core.extraction_storage import (  # noqa: F401
    SourceFactError,
    _SourceFactAuditSnapshot,
    audit_source_facts,
    insert_source_facts,
    read_extraction_evidence,
    read_source_dispositions,
    read_source_facts,
    read_source_headers,
    read_source_observations,
    read_source_sections,
    read_source_structured_account_claims,
    read_source_structured_facts,
)
from parsetrail.core.source_assessments import read_source_qualifications  # noqa: F401
from parsetrail.core.source_fact_models import (  # noqa: F401
    SourceComponentFacts,
    SourceDispositionFacts,
    SourceFacts,
    SourceFragmentFacts,
    SourceObservationFacts,
    SourceQualificationFacts,
    SourceSectionFacts,
    SourceStructuredAccountClaim,
    SourceStructuredFacts,
)
from parsetrail.core.source_fact_schema import FOREIGN_KEYS, OBJECTS, SQL, TABLES  # noqa: F401
