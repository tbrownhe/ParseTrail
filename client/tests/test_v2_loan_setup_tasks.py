"""Loan setup handoffs include waiting and blocked decisions without posting."""

from parsetrail.core.v2_profile_store import V2ProfileStore

from .test_v2_account_anchors import manual
from .test_v2_loan_setup import import_earlier_statement, preview, setup_profile
from .test_v2_origination import origination_profile


def test_waiting_ready_and_blocked_wells_tasks_survive_reopen(tmp_path):
    for case in ("waiting", "ready", "blocked"):
        path = tmp_path / f"{case}.db"
        source, _bank = setup_profile(path, bank=case != "waiting")
        with V2ProfileStore.open(path) as store:
            if case == "blocked":
                manual(store, account="loan", amount=-10000)
            before = store.connection.total_changes
            groups = store.loan_setup_tasks()
            assert store.connection.total_changes == before
            task = groups[0].tasks[0]
            assert task.source_sha256 == source and task.kind == "funding_setup"
            assert task.account_id == "loan" and groups[0].account_id == "loan"
            assert task.status == {"waiting": "waiting_for_funding", "ready": "ready", "blocked": "blocked"}[case]
            assert task.explanation and (bool(task.blockers) == (case == "blocked"))
            assert (
                next(item for item in store.document_summaries() if item.source_sha256 == source).pending_loan_setups
                == 1
            )
        with V2ProfileStore.open(path) as store:
            assert store.loan_setup_tasks() == groups


def test_completed_borrowing_is_omitted_but_withdrawal_restores_task(tmp_path):
    path = tmp_path / "complete.db"
    _, bank = setup_profile(path)
    with V2ProfileStore.open(path) as store:
        initial = store.loan_setup_tasks()[0].tasks[0]
        event = store.post_loan_setup_funding(preview(store, bank))
        assert store.loan_setup_tasks() == ()
        store.withdraw_loan_setup_funding(
            event.event_id, expected_version=event.version, reason="Correct reviewed borrowing"
        )
        restored = store.loan_setup_tasks()[0].tasks[0]
        assert restored.task_id == initial.task_id and restored.status == initial.status


def test_capital_amount_financed_has_stable_review_task_without_posting(tmp_path):
    path = tmp_path / "capital.db"
    origination_profile(path)
    with V2ProfileStore.open(path) as store:
        tasks = store.loan_setup_tasks()
        assert len(tasks) == 1 and len(tasks[0].tasks) == 1
        task = tasks[0].tasks[0]
        assert task.kind == "capital_origination" and task.status == "ready"
        assert task.account_id == "loan" and task.amount_minor == 1000000
        assert task.evidenced_date.isoformat() == "2026-01-15"
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()
    with V2ProfileStore.open(path) as store:
        assert store.loan_setup_tasks() == tasks


def test_source_scope_includes_earlier_pending_task_on_touched_account(tmp_path):
    path = tmp_path / "scoped.db"
    original, bank = setup_profile(path)
    with V2ProfileStore.open(path) as store:
        earlier = import_earlier_statement(store)
        scoped = store.loan_setup_tasks((original,))
        assert len(scoped) == 1 and scoped[0].tasks[0].source_sha256 == earlier
        bank_source = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (bank,)
        ).fetchone()[0]
        assert store.loan_setup_tasks((bank_source,)) == ()
        assert store.loan_setup_tasks(()) == ()


def test_unassigned_capital_task_is_blocked_and_scoped_by_its_source(tmp_path):
    path = tmp_path / "unassigned.db"
    origination_profile(path)
    with V2ProfileStore.open(path) as store:
        initial = store.loan_setup_tasks()[0].tasks[0]
        section = store.load_import(initial.source_sha256).evidence.payload.accounts[0]
        store.clear_source_account_binding(initial.source_sha256, section.source_identity, section.source_identity_form)
        groups = store.loan_setup_tasks((initial.source_sha256,))
        assert len(groups) == 1 and groups[0].account_id is None
        task = groups[0].tasks[0]
        assert task.task_id == initial.task_id and task.status == "blocked"
        assert "loan_account_assignment_required" in task.blockers and task.explanation
