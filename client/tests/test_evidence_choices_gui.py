"""Synthetic evidence-choice selection, impacts, recovery and compact geometry."""

from dataclasses import replace

from parsetrail.core.evidence_authority import (
    EvidenceAuthorityFact,
    EvidenceAuthorityGroup,
    EvidenceAuthorityHistory,
    EvidenceAuthorityImpact,
    EvidenceAuthorityPreview,
    EvidenceAuthoritySnapshot,
)
from parsetrail.gui import evidence_choices as module
from PySide6.QtCore import QObject, Qt, Signal


class Jobs(QObject):
    completed = Signal(object, object)
    failed = Signal(object, object)
    busy_changed = Signal(bool)

    def __init__(self, parent, *_args, **_kwargs):
        super().__init__(parent)
        self.commands = []
        self.writing = False

    def submit(self, key, command, **options):
        self.commands.append((key, command, options))
        return True

    def close(self):
        return not self.writing


def group(identity="group-a", *, protected=False):
    facts = tuple(
        EvidenceAuthorityFact(
            f"{identity}-{index}",
            ("a" if index < 3 else "b") * 64,
            "monetary_activity",
            "2026-11-03",
            "posted_date",
            amount,
            "USD",
            f"Synthetic activity {index}",
            index,
            protected and index < 3,
            "effective",
            index >= 3,
        )
        for index, amount in enumerate((10000, -5000, -5000, 10000, -5000, -5000))
    )
    return EvidenceAuthorityGroup(
        identity,
        "account-a",
        "Synthetic retirement with a long account label",
        "monetary_activity",
        "2026-11-01",
        "2026-11-30",
        facts,
        "protected" if protected else "pending",
        tuple(fact.fact_id for fact in facts[3:]),
        "More detailed source records; identity requires review.",
        ("Unique October activity and PDF closing controls remain outside this set.",),
        current_fact_ids=tuple(fact.fact_id for fact in facts[:3]),
    )


def dialog(qtbot, monkeypatch, groups):
    monkeypatch.setattr(module, "ProfileJobs", Jobs)
    view = module.EvidenceChoices("synthetic-profile.db")
    qtbot.addWidget(view)
    view.jobs.completed.emit("snapshot", EvidenceAuthoritySnapshot(tuple(groups), "basis", "profile"))
    view.show()
    return view


def test_checked_staged_ids_survive_filter_and_preview_includes_hidden(qtbot, monkeypatch):
    first, second = group(), replace(group("group-b"), account_name="Other account")
    view = dialog(qtbot, monkeypatch, (first, second))
    view.table.setCurrentCell(0, 0)
    view.choice.setCurrentIndex(1)
    view.differences.setChecked(True)
    view._stage()
    assert view.selected_ids == {first.group_id}
    view.search.setText("Other account")
    assert "1 hidden" in view.selected_count.text()
    assert view.selected_ids == {first.group_id}
    view.reason.setText("Prefer detailed export after inspecting records")
    view._preview_selected()
    key, command, _options = view.jobs.commands[-1]
    assert key == "preview"
    (selection,) = command.args[0]
    assert selection.group_id == first.group_id
    assert selection.effective_fact_ids == first.preferred_fact_ids
    assert selection.acknowledge_differences
    assert command.kwargs["expected_basis_sha256"] == "basis"
    view.reject()


def test_prior_history_stays_visible_but_cannot_omit_new_evidence(qtbot, monkeypatch):
    current = group()
    view = dialog(qtbot, monkeypatch, (current,))
    view.table.setCurrentCell(0, 0)
    earlier = EvidenceAuthorityHistory(
        "earlier-scope",
        1,
        "first-choice",
        "Reviewed original set",
        "manual",
        tuple(f.fact_id for f in current.facts[:2]),
        tuple(f.fact_id for f in current.facts[3:5]),
        (),
        "2026-12-08T12:00:00Z",
    )
    view.jobs.completed.emit(("history", current.group_id), (earlier,))
    assert view.history_choice.count() == 1
    assert "Reviewed original set" in view.history_choice.currentText()
    assert "More evidence" in view.history_note.text()
    assert not view.restore_button.isEnabled()
    view._busy(True)
    view._busy(False)
    assert not view.restore_button.isEnabled()
    view._restore()
    assert not view.staged
    view.reject()


def test_acknowledgment_after_staging_updates_intent_and_withdrawal_invalidates_preview(qtbot, monkeypatch):
    current = group()
    view = dialog(qtbot, monkeypatch, (current, group("other")))
    view.table.setCurrentCell(0, 0)
    view.choice.setCurrentIndex(1)
    view._stage()
    assert not view.staged[current.group_id].acknowledge_differences
    view.differences.setChecked(True)
    assert view.staged[current.group_id].acknowledge_differences
    view.table.setCurrentCell(1, 0)
    view.table.setCurrentCell(0, 0)
    assert view.differences.isChecked()
    assert view.choice.currentData() == "suggested"
    view.reason.setText("Compared the source records")
    view._preview_selected()
    selections = view.jobs.commands[-1][1].args[0]
    view.jobs.completed.emit(
        "preview", EvidenceAuthorityPreview(selections, (), (), "basis", "profile", "intent", view.reason.text())
    )
    assert view.apply_button.isEnabled()
    view.differences.setChecked(False)
    assert view.preview is None and not view.apply_button.isEnabled()
    assert "Preview ready" not in view.status.text()
    assert "Preview staged choices again" in view.status.text()
    assert not view.staged[current.group_id].acknowledge_differences
    assert view.selected_ids == {current.group_id}
    view.reject()


def test_keep_current_does_not_promote_pinned_supporting_aliases(qtbot, monkeypatch):
    current = group()
    current = replace(
        current,
        facts=tuple(
            replace(fact, pinned=True, current_role="supporting") if index == 5 else fact
            for index, fact in enumerate(current.facts)
        ),
    )
    view = dialog(qtbot, monkeypatch, (current,))
    view.table.setCurrentCell(0, 0)
    view._stage()
    assert view.staged[current.group_id].effective_fact_ids == current.current_fact_ids
    assert current.facts[5].fact_id in view.staged[current.group_id].supporting_fact_ids
    view.reject()


def test_keep_current_retains_protected_roots_and_blocked_preview_cannot_save(qtbot, monkeypatch):
    protected = group(protected=True)
    protected = replace(
        protected,
        facts=tuple(
            replace(fact, current_role="supporting") if index >= 3 else fact
            for index, fact in enumerate(protected.facts)
        ),
    )
    view = dialog(qtbot, monkeypatch, (protected,))
    view.table.setCurrentCell(0, 0)
    view._stage()
    selection = view.staged[protected.group_id]
    assert selection.effective_fact_ids == tuple(fact.fact_id for fact in protected.facts[:3])
    assert selection.supporting_fact_ids == protected.preferred_fact_ids
    assert selection.preferred_fact_ids == protected.preferred_fact_ids
    impact = EvidenceAuthorityImpact(
        protected.group_id,
        "protected_impact",
        3,
        3,
        selection.effective_fact_ids,
        10000,
        -10000,
        10000,
        -10000,
        ("Saved categories and tags stay on their current financial roots.",),
    )
    preview = EvidenceAuthorityPreview(
        (selection,),
        (impact,),
        ("Existing posted financial roots cannot be replaced.",),
        "basis",
        "profile",
        "intent",
        "Compare protected activity",
    )
    view.jobs.completed.emit("preview", preview)
    assert not view.apply_button.isEnabled()
    assert "positive +100.00" in view.impact.toPlainText()
    assert "negative −100.00" in view.impact.toPlainText()
    assert "BLOCKED" in view.impact.toPlainText()
    assert "PDF closing controls" in view.comparison.toPlainText()
    view.reject()


def test_unstaged_selected_groups_are_never_silently_skipped_and_failure_retains_draft(qtbot, monkeypatch):
    item = group()
    view = dialog(qtbot, monkeypatch, (item,))
    view.table.item(0, 0).setCheckState(Qt.Checked)
    view.reason.setText("Synthetic decision")
    before = len(view.jobs.commands)
    view._preview_selected()
    assert "every selected group" in view.status.text()
    assert len(view.jobs.commands) == before
    view.table.setCurrentCell(0, 0)
    view._stage()
    staged = dict(view.staged)
    view.jobs.failed.emit("apply", ValueError("stale evidence basis"))
    assert view.staged == staged
    assert "reconcile" in view.status.text()
    assert not view.apply_button.isEnabled()
    view.reject()


def test_compact_actions_remain_outside_scrolling_body(qtbot, monkeypatch, journey_artifacts):
    view = dialog(qtbot, monkeypatch, (group(protected=True),))
    view.table.setCurrentCell(0, 0)
    for width, height in ((900, 700), (1280, 800)):
        view.resize(width, height)
        qtbot.wait(30)
        assert view.width() == width and view.height() == height
        assert view.apply_button.isVisible()
        assert view.apply_button.mapTo(view, view.apply_button.rect().bottomRight()).y() < height
        assert view.scope.isVisible()
        assert not view.details_scroll.isAncestorOf(view.reason)
        assert view.reason.mapTo(view, view.reason.rect().bottomRight()).y() < height
        assert view.grab().save(str(journey_artifacts / f"choices-{width}.png"))
    view.reject()


def test_actual_service_saves_three_to_eleven_and_reopens_exact_choice(qtbot, tmp_path, journey_artifacts):
    from parsetrail.core.profile_store import ProfileStore

    from .scoped_preferences_helpers import isolated_preferences
    from .test_evidence_authority import aggregate_detail, setup

    profile = tmp_path / "profile.db"
    preferences = isolated_preferences(tmp_path / "settings.json")
    with ProfileStore.create(profile) as store:
        setup(store)
        _original, old, _detail, new, _keys = aggregate_detail(store)
    view = module.EvidenceChoices(profile, preferences_paths=preferences)
    qtbot.addWidget(view)
    view.show()
    qtbot.waitUntil(lambda: view.snapshot is not None and not view.jobs.pending, timeout=10000)
    view.table.setCurrentCell(0, 0)
    qtbot.waitUntil(lambda: not view.jobs.pending, timeout=10000)
    assert "3 records" in view.comparison.toPlainText()
    view.choice.setCurrentIndex(1)
    view._stage()
    view.differences.setChecked(True)
    assert next(iter(view.staged.values())).acknowledge_differences
    view.reason.setText("Compared three aggregates with eleven detailed source records")
    view._preview_selected()
    qtbot.waitUntil(lambda: view.preview is not None and not view.jobs.pending, timeout=10000)
    assert not view.preview.blockers
    assert "After: 11 records in use, 3 supporting" in view.impact.toPlainText()
    assert view.impact.mapTo(view.details_scroll.viewport(), view.impact.rect().topLeft()).y() >= 0
    assert (
        view.impact.mapTo(view.details_scroll.viewport(), view.impact.rect().bottomRight()).y()
        < view.details_scroll.viewport().height()
    )
    assert view.grab().save(str(journey_artifacts / "three-to-eleven-impact.png"))
    qtbot.mouseClick(view.apply_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: view.saved_changes and not view.jobs.pending, timeout=10000)
    assert view.comparison.toPlainText().startswith("CURRENT: 11 records")
    assert "awaiting evidence choice" not in view.comparison.toPlainText()
    assert view.history_choice.count() == 1
    assert "No saved choice" not in view.history_choice.currentText()
    view.reject()
    with ProfileStore.open(profile) as store:
        saved = store.evidence_authority_snapshot().groups[0]
        assert set(saved.current_fact_ids) == set(new)
        assert len(store.cash_activity_review_rows(None)) == 11
        assert set(old).isdisjoint(saved.current_fact_ids)
        assert len(store.evidence_authority_history()) == 1


def test_actual_service_blocks_replacing_ui_staging_and_retains_saved_roots(qtbot, tmp_path):
    from parsetrail.core.profile_store import ProfileStore

    from .scoped_preferences_helpers import isolated_preferences
    from .test_evidence_authority import aggregate_detail, setup

    profile = tmp_path / "profile.db"
    with ProfileStore.create(profile) as store:
        setup(store)
        _original, old, _detail, _new, _keys = aggregate_detail(store)
    view = module.EvidenceChoices(
        profile, preferences_paths=isolated_preferences(tmp_path / "settings.json"), ui_protected_fact_ids=old
    )
    qtbot.addWidget(view)
    view.show()
    qtbot.waitUntil(lambda: view.snapshot is not None and not view.jobs.pending, timeout=10000)
    view.table.setCurrentCell(0, 0)
    qtbot.waitUntil(lambda: not view.jobs.pending, timeout=10000)
    view.choice.setCurrentIndex(1)
    view.differences.setChecked(True)
    view._stage()
    view.reason.setText("Inspect proposed detailed records while old review choices are staged")
    view._preview_selected()
    qtbot.waitUntil(lambda: view.preview is not None and not view.jobs.pending, timeout=10000)
    assert any("Unsaved review choices" in blocker for blocker in view.preview.blockers)
    assert not view.apply_button.isEnabled()
    staged = dict(view.staged)
    view.jobs.failed.emit("preview", ValueError("Synthetic stale basis"))
    assert view.staged == staged
    view.reject()
