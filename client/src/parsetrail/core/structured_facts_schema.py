"""Additive typed structured records, installed in the source schema registry."""


def install(table):
    table(
        "SourceStructuredFacts",
        (
            ("fact_id", "INTEGER", 0, 1),
            ("extraction_id", "INTEGER", 1, 0),
            ("ordinal", "INTEGER", 1, 0),
            ("occurrence", "INTEGER", 1, 0),
            ("fact_kind", "TEXT", 1, 0),
            ("record_type", "TEXT", 1, 0),
            *(
                (name, "TEXT", 0, 0)
                for name in (
                    "source_account",
                    "source_account_form",
                    "currency",
                    "primary_date",
                    "primary_date_role",
                    "amount_decimal",
                    "period_start",
                    "period_end",
                    "noncandidate_reason",
                )
            ),
            ("amount_minor", "INTEGER", 0, 0),
            ("external_identity_key", "BLOB", 0, 0),
            ("observation_row_id", "INTEGER", 0, 0),
        ),
        (
            (("fact_id", "extraction_id"), "SourceFactNodes", ("node_id", "extraction_id")),
            (("observation_row_id", "extraction_id"), "SourceObservations", ("row_id", "extraction_id")),
        ),
        (
            "ordinal>=0",
            "occurrence>=0",
            "fact_kind IN ('monetary_activity','security_activity','position',"
            "'control_balance','account_value_movement','security_metadata','unsupported')",
            "external_identity_key IS NULL OR (typeof(external_identity_key)='blob' AND length(external_identity_key)=32)",
        ),
        (("extraction_id", "ordinal"), ("fact_id", "extraction_id")),
    )
    table(
        "SourceStructuredFields",
        (
            ("field_id", "INTEGER", 0, 1),
            ("extraction_id", "INTEGER", 1, 0),
            ("fact_id", "INTEGER", 1, 0),
            ("ordinal", "INTEGER", 1, 0),
            *((name, "TEXT", 1, 0) for name in ("role", "source_name", "value_kind", "raw")),
            *((name, "TEXT", 0, 0) for name in ("value_text", "value_decimal", "value_iso")),
        ),
        (
            (("field_id", "extraction_id"), "SourceFactNodes", ("node_id", "extraction_id")),
            (("fact_id", "extraction_id"), "SourceStructuredFacts", ("fact_id", "extraction_id")),
        ),
        (
            "ordinal>=0",
            "(value_kind='text' AND value_text IS NOT NULL AND value_decimal IS NULL AND value_iso IS NULL)"
            " OR (value_kind='decimal' AND value_decimal IS NOT NULL AND value_text IS NULL AND value_iso IS NULL)"
            " OR (value_kind='date' AND value_iso IS NOT NULL AND value_text IS NULL AND value_decimal IS NULL)",
        ),
        (("fact_id", "ordinal"),),
    )
