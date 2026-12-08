"""Source-date balances do not depend on financial categorization or posting."""

import hashlib
from datetime import date, timedelta

import pytest
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from devtools.parser_engine_pilot.test_table_bank_source_output import DEFINITION, SOURCE

from . import test_source_values as source_values_tests
from .test_account_anchors import value
from .test_account_daily_balances import curve, daily_points, history
from .test_account_positions import _profile, _review_and_post
from .test_source_openings import _variant
from .test_source_values import setup

samples = source_values_tests.samples


def points(snapshot):
    return daily_points(snapshot)


def copy_statement(store, original, *, label="repeat", offset=0, shift=0, move_first=0):
    source = SOURCE + label.encode()
    evidence = _variant(original, source)
    payload, section = evidence.payload, evidence.payload.accounts[0]
    rows = []
    for index, row in enumerate(section.rows):
        day = date.fromisoformat(row.date.iso) + timedelta(days=shift + (move_first if index == 0 else 0))
        rows.append(row.model_copy(update={"date": row.date.model_copy(update={"iso": day.isoformat()})}))
    section = section.model_copy(
        update={
            "opening": section.opening.model_copy(update={"minor": section.opening.minor + offset}),
            "closing": section.closing.model_copy(update={"minor": section.closing.minor + offset}),
            "rows": tuple(rows),
        }
    )
    payload = payload.model_copy(
        update={
            "start": payload.start.model_copy(
                update={"iso": (date.fromisoformat(payload.start.iso) + timedelta(days=shift)).isoformat()}
            ),
            "end": payload.end.model_copy(
                update={"iso": (date.fromisoformat(payload.end.iso) + timedelta(days=shift)).isoformat()}
            ),
            "accounts": (section,),
        }
    )
    evidence = evidence.model_copy(update={"payload": payload})
    store.import_source(source, DEFINITION, evidence, suffix=".pdf")
    store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "cash")
    return evidence


def test_unreviewed_source_curve_exact_then_unchanged_by_review_and_journals(tmp_path):
    path = tmp_path / "source.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        before = history(store)
        actual = points(before)
        assert actual[date(2026, 1, 1)].debit_minor == 10000
        assert actual[date(2026, 1, 5)].debit_minor == 11000
        assert actual[date(2026, 1, 10)].debit_minor == actual[date(2026, 1, 31)].debit_minor == 9000
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
        _review_and_post(store, evidence)
        after = history(store)
        assert [(p.date, p.debit_minor) for p in curve(after).points] == [
            (p.date, p.debit_minor) for p in curve(before).points
        ]
        assert after.reconstruction.debit_minor == 9000


@pytest.mark.parametrize(
    "family",
    [
        "occu-card-pilot-definition.json",
        "legacy-citi-pilot-definition.json",
        "middle-citi-table-pilot-definition.json",
        "recent-citi-pilot-definition.json",
        "capital-one-loan-pilot-definition.json",
        "wells-loan-pilot-definition.json",
    ],
)
def test_finite_cards_header_interest_and_principal_match_exact_source_closes(tmp_path, samples, family):
    path = tmp_path / "family.db"
    evidence = setup(path, samples, family)
    section = evidence.payload.accounts[0]
    end = date.fromisoformat(evidence.payload.end.iso)
    start = date.fromisoformat(evidence.payload.start.iso or min(row.date.iso for row in section.rows))
    sign = -1 if family == "capital-one-loan-pilot-definition.json" else 1
    closing = section.closing.minor * sign
    changes = {}
    for row in section.rows:
        if row.row_role not in {"activity", "header_charge"}:
            continue
        amount = row.amount.minor
        if section.balance_scope == "principal_component":
            amount = next((part.amount.minor for part in row.components if part.role == "principal"), 0) * sign
        changes[row.date.iso] = changes.get(row.date.iso, 0) + amount
    with ProfileStore.open(path) as store:
        snapshot = store.account_history_snapshot("target", start=start, end=end + timedelta(days=1), as_of=end)
        assert snapshot.reconstruction.debit_minor == closing
        actual = points(snapshot)
        assert actual[end].debit_minor == closing
        for day, point in actual.items():
            assert point.debit_minor == closing - sum(
                amount for source_day, amount in changes.items() if source_day > day.isoformat()
            )
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
        if family == "occu-card-pilot-definition.json":
            assert "header charges" in curve(snapshot).qualification


def test_agreeing_repeated_documents_are_alternatives_not_added(tmp_path):
    path = tmp_path / "repeats.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        original = history(store)
        copy_statement(store, evidence)
        duplicated = history(store)
        assert [(p.date, p.debit_minor) for p in curve(duplicated).points] == [
            (p.date, p.debit_minor) for p in curve(original).points
        ]
        assert len(duplicated.reconstruction.anchor_points) == 2
        assert not any(change.difference_debit_minor for change in duplicated.reconstruction.reference_changes)


def test_disagreeing_overlap_is_unknown_until_resolved_close(tmp_path):
    path = tmp_path / "overlap.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        copy_statement(store, evidence, move_first=1)
        snapshot = history(store)
        actual = points(snapshot)
        assert actual[date(2026, 1, 4)].debit_minor == 10000
        assert actual[date(2026, 1, 5)].debit_minor is None
        assert actual[date(2026, 1, 30)].debit_minor is None
        assert actual[date(2026, 1, 31)].debit_minor == 9000
        assert actual[date(2026, 1, 4)].segment_id != actual[date(2026, 1, 31)].segment_id
        assert snapshot.reconstruction.status == "known"


def test_changed_export_amount_preserves_earlier_curve_and_next_observed_balance(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_evidence_authority import amount_source, choice

    path = tmp_path / "changed-export.db"
    evidence = _profile(path)
    captured = evidence.payload.accounts[0].rows[0]
    old = source_observation_reference(evidence, captured.row_id)
    with ProfileStore.open(path) as store:
        _export, new = amount_source(
            store,
            "Changed bank export",
            ((captured.date.iso, captured.amount.minor + 100, captured.description.text),),
        )
        unresolved = history(store, as_of=date(2026, 1, 15))
        actual = points(unresolved)
        assert actual[date(2026, 1, 4)].debit_minor == 10000
        assert actual[date(2026, 1, 5)].debit_minor is None
        assert unresolved.reconstruction.uncertainty_reference.route == "evidence_choices"
        assert "review evidence choices" in " ".join(unresolved.reconstruction.qualifications)

        # The independently printed ending balance remains a dated observation.
        later = history(store)
        assert points(later)[date(2026, 1, 30)].debit_minor is None
        assert points(later)[date(2026, 1, 31)].debit_minor == 9000

        store.apply_evidence_authority(choice(store, (old,), new), request_id="retain-statement-basis")
        resolved = history(store, as_of=date(2026, 1, 15))
        assert points(resolved)[date(2026, 1, 5)].debit_minor == 11000
        assert resolved.reconstruction.debit_minor == 9000
        assert resolved.reconstruction.uncertainty_reference is None


def test_pending_aggregate_detail_balance_links_evidence_choices_and_sums_selected_once(tmp_path):
    from .test_evidence_authority import aggregate_detail, choice
    from .test_source_overlap import setup as setup_export

    with ProfileStore.create(tmp_path / "aggregate-detail.db") as store:
        setup_export(store)
        value(store, amount=0, day=date(2026, 9, 30))
        _original, old, _detailed, new, _keys = aggregate_detail(store)

        def account_history():
            return store.account_history_snapshot(
                "cash", start=date(2026, 9, 30), end=date(2026, 10, 4), as_of=date(2026, 10, 3)
            )

        pending = account_history()
        assert pending.reconstruction.debit_minor is None
        assert pending.reconstruction.uncertainty_reference.route == "evidence_choices"
        assert points(pending)[date(2026, 9, 30)].debit_minor == 0
        store.apply_evidence_authority(choice(store, new, old), request_id="selected-detail-balance")
        selected = account_history()
        assert selected.reconstruction.debit_minor == -100000
        assert selected.reconstruction.uncertainty_reference is None


def test_exact_partial_source_replacement_retains_statement_balance_proof(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_evidence_authority import amount_source, choice

    path = tmp_path / "exact-partial.db"
    evidence = _profile(path)
    captured = evidence.payload.accounts[0].rows[0]
    original_row = source_observation_reference(evidence, captured.row_id)
    with ProfileStore.open(path) as store:
        _export, new = amount_source(
            store,
            "Equivalent bank export",
            ((captured.date.iso, captured.amount.minor, captured.description.text),),
        )
        store.apply_evidence_authority(choice(store, new, (original_row,)), request_id="equivalent-partial")
        snapshot = history(store, as_of=date(2026, 1, 15))
        actual = points(snapshot)
        assert actual[date(2026, 1, 4)].debit_minor == 10000
        assert actual[date(2026, 1, 5)].debit_minor == 11000
        assert snapshot.reconstruction.debit_minor == 9000
        assert snapshot.reconstruction.uncertainty_reference is None
        assert "exactly equivalent selected activity" in " ".join(snapshot.reconstruction.qualifications)
        assert original_row in store.source_overlap_posting_blocks((original_row,))
        assert not store.source_overlap_posting_blocks(new)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_partial_curve_equivalence_requires_exact_occurrence_multiplicity(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_evidence_authority import amount_source, choice

    seed = tmp_path / "seed.db"
    original = _profile(seed)
    with ProfileStore.open(seed, read_only=True) as store:
        declaration = store.load_import(original.source_sha256).definition
    content = b"%PDF-two-separate-captured-credits"
    evidence = _variant(original, content)
    section = evidence.payload.accounts[0]
    first, last = section.rows
    duplicate = first.model_copy(
        update={"row_id": hashlib.sha256(b"second-captured-credit").hexdigest(), "occurrence": 1}
    )
    section = section.model_copy(
        update={
            "rows": (first, duplicate, last),
            "closing": section.closing.model_copy(update={"minor": 10000}),
        }
    )
    evidence = evidence.model_copy(update={"payload": evidence.payload.model_copy(update={"accounts": (section,)})})
    with ProfileStore.create(tmp_path / "multiplicity.db") as store:
        store.add_financial_account(FinancialAccount("cash", "Cash", "asset", None, product_type="checking"))
        store.import_source(content, declaration, evidence, suffix=".pdf")
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "cash")
        _export, new = amount_source(
            store,
            "Single selected credit",
            ((first.date.iso, first.amount.minor, first.description.text),),
        )
        old = tuple(source_observation_reference(evidence, row.row_id) for row in (first, duplicate))
        store.apply_evidence_authority(choice(store, new, old), request_id="one-selected-credit")
        snapshot = history(store, as_of=date(2026, 1, 15))
        assert snapshot.reconstruction.debit_minor is None
        assert "exactly equivalent selected activity" not in " ".join(snapshot.reconstruction.qualifications)


def test_new_statement_preserves_earlier_history_and_exposes_reference_update(tmp_path):
    path = tmp_path / "new-period.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        before = points(history(store))
        added = copy_statement(store, evidence, label="february", shift=31, offset=10000)
        cutoff = date.fromisoformat(added.payload.end.iso)
        snapshot = history(store, end=cutoff + timedelta(days=1), as_of=cutoff)
        after = points(snapshot)
        assert {day: p.debit_minor for day, p in after.items() if day <= date(2026, 1, 31)} == {
            day: p.debit_minor for day, p in before.items()
        }
        assert after[date(2026, 2, 1)].debit_minor == 20000
        assert after[date(2026, 1, 31)].segment_id != after[date(2026, 2, 1)].segment_id
        change = next(
            change for change in snapshot.reconstruction.reference_changes if change.reference.date == date(2026, 2, 1)
        )
        assert (change.reconstructed_debit_minor, change.reference.debit_minor, change.difference_debit_minor) == (
            9000,
            20000,
            11000,
        )
        marker = next(s for s in snapshot.series if s.series_id == "reference_update").points[0]
        assert marker.debit_minor == 20000 and "no journal entry" in marker.basis
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


def test_manual_mid_statement_reference_is_eod_and_governs_until_next_close(tmp_path):
    path = tmp_path / "manual.db"
    _profile(path)
    with ProfileStore.open(path) as store:
        value(store, amount=5000, day=date(2026, 1, 5))
        snapshot = history(store)
        actual = points(snapshot)
        assert actual[date(2026, 1, 4)].debit_minor == 10000
        assert actual[date(2026, 1, 5)].debit_minor == actual[date(2026, 1, 9)].debit_minor == 5000
        assert actual[date(2026, 1, 10)].debit_minor == actual[date(2026, 1, 30)].debit_minor == 3000
        assert actual[date(2026, 1, 31)].debit_minor == 9000
        changes = snapshot.reconstruction.reference_changes
        first = next(c for c in changes if c.reference.date == date(2026, 1, 5))
        assert (first.reconstructed_debit_minor, first.difference_debit_minor) == (11000, -6000)


def test_invalid_statement_equation_refuses_interior_but_retains_closing(tmp_path):
    path = tmp_path / "invalid.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        # Remove the original binding; import a separate admitted, explicitly
        # unverified equation with a contrary opening and unchanged close.
        section = evidence.payload.accounts[0]
        store.add_financial_account(FinancialAccount("other", "Other", "asset", None))
        store.bind_source_account(
            evidence.source_sha256, section.source_identity, section.source_identity_form, "other"
        )
        source = SOURCE + b"-bad-equation"
        bad = _variant(evidence, source, opening_minor=20000)
        store.import_source(source, DEFINITION, bad, suffix=".pdf")
        store.bind_source_account(bad.source_sha256, section.source_identity, section.source_identity_form, "cash")
        snapshot = history(store)
        assert snapshot.reconstruction.earliest_date == date(2026, 1, 31)
        assert {p.debit_minor for p in curve(snapshot).points} == {9000}
        assert "equations disagree" in curve(snapshot).qualification


@pytest.mark.parametrize("family", ["mohela-pilot-definition.json", "mohela-account-history-definition.json"])
@pytest.mark.parametrize("kind,direction", [("Payment", -1), ("Disbursement", 1), ("Capitalized Interest", 1)])
def test_mohela_manual_principal_reference_backprojects_source_components(tmp_path, samples, family, kind, direction):
    from .test_guided_loan_resolution import money

    path = tmp_path / "export.db"
    detailed = family == "mohela-pilot-definition.json"
    definition = samples[family][1]
    source = (
        '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
        + "Date,"
        + ("LoanName," if detailed else "")
        + "Description,Principal,Interest,Fees,Total"
        + (",UnpaidPrincipalBalanceValue" if detailed else "")
        + ",\n"
        + "".join(
            f"{day},"
            + ("123-1 Loan A," if detailed else "")
            + f"{kind},{money(principal * direction)},$0.00,$0.00,{money(principal * direction)}"
            + (",Unavailable" if detailed else "")
            + ",\n"
            for day, principal in (("01/05/2026", 7000), ("01/10/2026", 2000))
        )
    ).encode()
    evidence = build_source_evidence(source, definition, suffix=".csv")
    with ProfileStore.create(path) as store:
        store.import_source(source, definition, evidence, suffix=".csv")
        store.add_financial_account(
            FinancialAccount("loan", "Loan", "liability", None, tracking_scope="principal_component")
        )
        if detailed:
            row = evidence.payload.rows[0]
            store.bind_source_account(evidence.source_sha256, row.source_account, row.source_account_form, "loan")
        else:
            store.assert_file_account(evidence.source_sha256, "loan")
    with ProfileStore.open(path) as store:
        value(store, account="loan", amount=-100000, day=date(2026, 1, 8))
        snapshot = store.account_history_snapshot(
            "loan", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        actual = points(snapshot)
        assert actual[date(2026, 1, 5)].debit_minor == -100000
        assert actual[date(2026, 1, 10)].debit_minor == -100000 - 2000 * direction
        assert snapshot.reconstruction.debit_minor == -100000 - 2000 * direction
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


def test_source_snapshot_is_readonly_bounded_and_cancellable(tmp_path):
    path = tmp_path / "readonly.db"
    _profile(path)
    before = path.read_bytes()
    with ProfileStore.open(path, read_only=True) as store:
        sql = []
        store.connection.set_trace_callback(sql.append)
        snapshot = history(store, start=date.min, end=date(2027, 1, 1), as_of=date(2026, 12, 6), point_budget=16)
        store.connection.set_trace_callback(None)
        assert snapshot.returned_point_count <= 16
        assert (curve(snapshot).minimum_debit_minor, curve(snapshot).maximum_debit_minor) == (9000, 11000)
        assert not any("SourceOriginals" in statement or "SourceFactRawFields" in statement for statement in sql)
        assert sum(statement.lstrip().upper().startswith(("SELECT", "WITH")) for statement in sql) <= 22
        assert store.connection.total_changes == 0
    assert path.read_bytes() == before


def test_partial_first_statement_uses_source_opening_and_first_day_once(tmp_path):
    path = tmp_path / "partial.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        # Move the first printed $10 credit to the first inclusive day.
        store.add_financial_account(FinancialAccount("other", "Other", "asset", None))
        section = evidence.payload.accounts[0]
        store.bind_source_account(
            evidence.source_sha256, section.source_identity, section.source_identity_form, "other"
        )
        copy_statement(store, evidence, label="first-day", move_first=-4)
        snapshot = history(store, as_of=date(2026, 1, 15))
        actual = points(snapshot)
        assert actual[date(2026, 1, 1)].debit_minor == 11000
        assert actual[date(2026, 1, 10)].debit_minor == snapshot.reconstruction.debit_minor == 9000
        anchor = snapshot.reconstruction.anchor_points[0]
        assert (anchor.series, anchor.date, anchor.debit_minor) == ("source_opening", date(2025, 12, 31), 10000)
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


@pytest.mark.parametrize("decision,expected", [("distinct", 9200), ("repeat", 9600)])
def test_export_identity_is_explicit_and_independent_of_categorization(tmp_path, decision, expected):
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_source_overlap import review, source
    from .test_source_overlap import setup as setup_export

    with ProfileStore.create(tmp_path / "export-identity.db") as store:
        setup_export(store)
        first = source(store, "First", source_date="01/10/2026")
        second = source(store, "Second", source_date="01/10/2026")
        a, b = (source_observation_reference(e, e.payload.rows[0].row_id) for e in (first, second))
        value(store, amount=10000, day=date(2026, 1, 9))
        unresolved = history(store)
        assert unresolved.reconstruction.debit_minor is None
        assert unresolved.reconstruction.uncertainty_reference.route == "source_overlap"
        assert unresolved.reconstruction.uncertainty_reference.row_id in {a, b}
        review(store, a, b, decision, retained=a)
        resolved = history(store)
        assert resolved.reconstruction.debit_minor == expected
        assert resolved.reconstruction.uncertainty_reference is None
        if decision == "repeat":
            store.post_reviewed_cash_category(a, "expense:food", reason="Categorization only")
            assert history(store).reconstruction.debit_minor == expected
        review(store, a, b, "pending")
        assert history(store).reconstruction.debit_minor is None
        value(store, amount=7000, day=date(2026, 1, 20))
        assert history(store).reconstruction.debit_minor == 7000
        assert history(store).reconstruction.uncertainty_reference is None


def test_export_repeat_supporter_outsider_requires_its_own_distinct_decision(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_source_overlap import review, source
    from .test_source_overlap import setup as setup_export

    with ProfileStore.create(tmp_path / "supporters.db") as store:
        setup_export(store)
        evidence = tuple(source(store, label, source_date="01/10/2026") for label in ("A", "B", "C"))
        a, b, c = tuple(source_observation_reference(e, e.payload.rows[0].row_id) for e in evidence)
        value(store, amount=10000, day=date(2026, 1, 9))
        review(store, a, b, "repeat", retained=a)
        review(store, a, c, "distinct")
        assert history(store).reconstruction.debit_minor is None
        review(store, b, c, "distinct")
        assert history(store).reconstruction.debit_minor == 9200


def test_same_source_occurrences_and_different_export_amounts_are_added(tmp_path):
    from .test_source_overlap import setup as setup_export
    from .test_source_overlap import source

    with ProfileStore.create(tmp_path / "distinct-shapes.db") as store:
        setup_export(store)
        source(store, "Same document", count=2, source_date="01/10/2026")
        source(store, "Other amount", amount="-$3.00", source_date="01/10/2026")
        value(store, amount=10000, day=date(2026, 1, 9))
        assert history(store).reconstruction.debit_minor == 8900


@pytest.mark.parametrize("shape", ["fee_only", "wrong_scope"])
def test_unsupported_source_shape_leaves_unknown_until_explicit_reference(tmp_path, shape):
    from parsetrail.core.source_evidence import ComponentEvidence

    from .test_source_overlap import DEFINITION as EXPORT_DEFINITION
    from .test_source_overlap import setup as setup_export

    path = tmp_path / "unsupported.db"
    if shape == "wrong_scope":
        original = _profile(path)
        with ProfileStore.open(path) as store:
            section = original.payload.accounts[0]
            store.add_financial_account(FinancialAccount("other", "Other", "asset", None))
            store.bind_source_account(
                original.source_sha256, section.source_identity, section.source_identity_form, "other"
            )
            source = SOURCE + b"-wrong-scope"
            modified = _variant(original, source)
            modified = modified.model_copy(
                update={
                    "payload": modified.payload.model_copy(
                        update={
                            "accounts": (
                                modified.payload.accounts[0].model_copy(update={"balance_scope": "cash_component"}),
                            ),
                        }
                    )
                }
            )
            store.import_source(source, DEFINITION, modified, suffix=".pdf")
            store.bind_source_account(
                modified.source_sha256, section.source_identity, section.source_identity_form, "cash"
            )
    else:
        source = b"Date,Account,Description,Amount,ReportedBalance\n01/10/2026,Checking A,Fee only,-$4.00,Unavailable\n"
        evidence = build_source_evidence(source, EXPORT_DEFINITION, suffix=".csv")
        row = evidence.payload.rows[0]
        evidence = evidence.model_copy(
            update={
                "payload": evidence.payload.model_copy(
                    update={
                        "rows": (
                            row.model_copy(update={"components": (ComponentEvidence(role="fee", amount=row.amount),)}),
                        )
                    }
                )
            }
        )
        with ProfileStore.create(path) as store:
            setup_export(store)
            store.import_source(source, EXPORT_DEFINITION, evidence, suffix=".csv")
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    with ProfileStore.open(path) as store:
        value(store, amount=10000, day=date(2026, 1, 1))
        unknown = history(store)
        assert unknown.reconstruction.debit_minor is None
        assert "lack a supported exact scoped movement" in curve(unknown).qualification
        value(store, amount=7000, day=date(2026, 1, 20))
        assert history(store).reconstruction.debit_minor == 7000


def test_earlier_conflict_is_not_backfilled_from_later_reference(tmp_path):
    from .test_source_overlap import setup as setup_export
    from .test_source_overlap import source

    with ProfileStore.create(tmp_path / "no-backfill.db") as store:
        setup_export(store)
        source(store, "Activity", source_date="01/10/2026")
        value(store, amount=10000, day=date(2026, 1, 1))
        frame = store.account_anchor_snapshot("cash")
        store.record_reviewed_dated_value(
            "cash",
            amount_minor=11000,
            value_date=date(2026, 1, 1),
            tracking_scope="account_total",
            reference="Contrary",
            reason="Preserve earlier conflict",
            expected_basis_sha256=frame.basis_sha256,
            allow_conflict=True,
        )
        value(store, amount=7000, day=date(2026, 1, 20))
        snapshot = history(store)
        assert snapshot.reconstruction.earliest_date == date(2026, 1, 20)
        assert min(points(snapshot)) == date(2026, 1, 20)


def test_export_supporting_statement_root_is_represented_once_in_source_deltas(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_source_overlap import review, source

    path = tmp_path / "statement-root.db"
    original = _profile(path)
    with ProfileStore.open(path) as store:
        first_row = original.payload.accounts[0].rows[0]
        root = source_observation_reference(original, first_row.row_id)
        support = source(store, "Same printed credit", amount="$10.00", source_date="01/05/2026")
        supporter = source_observation_reference(support, support.payload.rows[0].row_id)
        source(store, "Another exported row", amount="$3.00", source_date="01/20/2026")
        review(store, root, supporter, "repeat", retained=root)
        value(store, amount=5000, day=date(2026, 1, 4))
        snapshot = history(store)
        actual = points(snapshot)
        assert actual[date(2026, 1, 5)].debit_minor == 6000
        # The export has no representation of the statement's Jan10 debit.
        # Its incomplete alternative must not invent an agreeing daily change.
        assert actual[date(2026, 1, 10)].debit_minor is None
        assert actual[date(2026, 1, 31)].debit_minor == 9000


def test_identity_resource_refusal_retains_saved_distinct_decisions(tmp_path, monkeypatch):
    from parsetrail.core import account_source_balances
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_source_overlap import review, source
    from .test_source_overlap import setup as setup_export

    with ProfileStore.create(tmp_path / "resource.db") as store:
        setup_export(store)
        evidence = tuple(source(store, label, source_date="01/10/2026") for label in ("A", "B", "C"))
        a, b, c = tuple(source_observation_reference(e, e.payload.rows[0].row_id) for e in evidence)
        for left, right in ((a, b), (a, c), (b, c)):
            review(store, left, right, "distinct")
        value(store, amount=10000, day=date(2026, 1, 9))
        monkeypatch.setattr(account_source_balances, "MAX_EXPORT_IDENTITY_EDGES", 1)
        snapshot = history(store)
        assert snapshot.reconstruction.debit_minor is None
        assert snapshot.reconstruction.uncertainty_reference.route == "activity"
        assert "resource budget" in curve(snapshot).qualification
        assert "unresolved cross-source identity" not in curve(snapshot).qualification
        assert store.connection.execute(
            "SELECT COUNT(*) FROM SourceOverlapReviews WHERE decision='distinct'"
        ).fetchone() == (3,)


def test_new_reference_conflict_does_not_reuse_historical_export_action(tmp_path):
    from .test_source_overlap import setup as setup_export
    from .test_source_overlap import source

    with ProfileStore.create(tmp_path / "new-conflict.db") as store:
        setup_export(store)
        source(store, "A", source_date="01/05/2026")
        source(store, "B", source_date="01/05/2026")
        value(store, amount=10000, day=date(2026, 1, 1))
        assert history(store).reconstruction.uncertainty_reference.route == "source_overlap"
        value(store, amount=7000, day=date(2026, 1, 10))
        value(store, amount=6000, day=date(2026, 1, 25))
        frame = store.account_anchor_snapshot("cash")
        store.record_reviewed_dated_value(
            "cash",
            amount_minor=5000,
            value_date=date(2026, 1, 25),
            tracking_scope="account_total",
            reference="Contrary",
            reason="New reference conflict",
            expected_basis_sha256=frame.basis_sha256,
            allow_conflict=True,
        )
        snapshot = history(store)
        assert snapshot.reconstruction.status == "conflict"
        assert snapshot.reconstruction.uncertainty_reference is None


def test_source_prefix_exceeding_sqlite_integer_range_stays_exact(tmp_path):
    path = tmp_path / "large-source.db"
    evidence = _profile(path)
    amount, count = 9_000_000_000_000_000, 1025
    with ProfileStore.open(path) as store:
        old = evidence.payload.accounts[0]
        store.add_financial_account(FinancialAccount("other", "Other", "asset", None))
        store.bind_source_account(evidence.source_sha256, old.source_identity, old.source_identity_form, "other")
        source = SOURCE + b"-exact-large-source"
        modified = _variant(evidence, source)
        rows = tuple(
            row.model_copy(
                update={
                    "row_id": hashlib.sha256(f"large:{direction}:{i}".encode()).hexdigest(),
                    "occurrence": i,
                    "amount": row.amount.model_copy(
                        update={
                            "raw": ("-" if direction < 0 else "") + "$90,000,000,000,000.00",
                            "minor": amount * direction,
                        }
                    ),
                }
            )
            for row, direction in zip(modified.payload.accounts[0].rows, (1, -1), strict=True)
            for i in range(count)
        )
        zero = old.opening.model_copy(update={"raw": "$0.00", "minor": 0})
        section = modified.payload.accounts[0].model_copy(update={"opening": zero, "closing": zero, "rows": rows})
        modified = modified.model_copy(update={"payload": modified.payload.model_copy(update={"accounts": (section,)})})
        store.import_source(source, DEFINITION, modified, suffix=".pdf")
        store.bind_source_account(modified.source_sha256, section.source_identity, section.source_identity_form, "cash")
        snapshot = history(store, point_budget=16)
        assert curve(snapshot).maximum_debit_minor == amount * count > 2**63 - 1
        assert points(snapshot)[date(2026, 1, 5)].debit_minor == amount * count
        assert points(snapshot)[date(2026, 1, 10)].debit_minor == snapshot.reconstruction.debit_minor == 0


@pytest.mark.parametrize("contrary_last", [False, True])
def test_anchor_metadata_cap_is_qualified_after_complete_agreement_check(tmp_path, contrary_last):
    from parsetrail.core.account_source_balances import source_daily_model

    account = FinancialAccount("cash", "Cash", "asset", None)
    # Exact admitted-row projection shape; no need to persist 257 independent
    # decisions to exercise the read model's disclosure and agreement boundary.
    values = tuple(
        (
            index,
            "cash",
            "2026-01-31",
            456 if contrary_last and index == 257 else 123,
            "account_total",
            f"Independent reference {index}",
            "Synthetic projection",
            "2026-01-31",
            "manual",
            None,
            "active",
            None,
            None,
        )
        for index in range(1, 258)
    )
    with ProfileStore.create(tmp_path / "metadata.db") as store:
        store.add_financial_account(account)
        model = source_daily_model(store, account, '["cash"]', (), values, date(2026, 1, 31), "missing", None, 0, None)
        assert len(model.reconstruction.anchor_points) == 256
        assert "Showing 256 of 257 latest anchor references" in "; ".join(model.reconstruction.qualifications)
        assert model.reconstruction.status == ("conflict" if contrary_last else "known")
        assert model.reconstruction.debit_minor == (None if contrary_last else 123)


@pytest.mark.parametrize("limited", [False, True])
def test_unsupported_retained_root_keeps_safe_uncertainty_date(tmp_path, monkeypatch, limited):
    from parsetrail.core import account_source_balances
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_source_overlap import review, source

    path = tmp_path / "unsupported-root.db"
    statement = _profile(path)
    with ProfileStore.open(path) as store:
        root = source_observation_reference(statement, statement.payload.accounts[0].rows[0].row_id)
        support = source(store, "Supporting credit", amount="$10.00", source_date="01/05/2026")
        outsider = source(store, "Other credit", amount="$10.00", source_date="01/05/2026")
        support_id = source_observation_reference(support, support.payload.rows[0].row_id)
        outsider_id = source_observation_reference(outsider, outsider.payload.rows[0].row_id)
        review(store, root, support_id, "repeat", retained=root)
        if limited:
            review(store, root, outsider_id, "distinct")
            review(store, support_id, outsider_id, "distinct")
            monkeypatch.setattr(account_source_balances, "MAX_EXPORT_IDENTITY_EDGES", 0)
        value(store, amount=5000, day=date(2026, 1, 4))
        original_union = account_source_balances._export_union

        def without_root_movement(store, curves, source_rows, export_rows, movement_rows, account, check):
            # Model a retained admitted source whose shape cannot supply a
            # normalized scoped delta. Identity and portable provenance remain.
            storage_id = next(identifier for identifier, row in source_rows.items() if row[5] == root)
            movement_rows.pop(storage_id)
            return original_union(store, curves, source_rows, export_rows, movement_rows, account, check)

        monkeypatch.setattr(account_source_balances, "_export_union", without_root_movement)
        snapshot = history(store, as_of=date(2026, 1, 15))
        assert snapshot.reconstruction.debit_minor is None
        action = snapshot.reconstruction.uncertainty_reference
        assert action.route == ("activity" if limited else "source_overlap")
        if not limited:
            assert action.row_id in {root, outsider_id}
        assert (
            "resource budget" in curve(snapshot).qualification
            if limited
            else "unresolved cross-source identity" in curve(snapshot).qualification
        )
