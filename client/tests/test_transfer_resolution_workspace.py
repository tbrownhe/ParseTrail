"""Synthetic DTO interaction checks, independent of financial write policy."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from parsetrail.core.preferences import Preferences
from parsetrail.core.resolution import ResolutionCandidate, ResolutionItem, ResolutionLink, ResolutionSnapshot
from parsetrail.core.resolution_batch import ResolutionPlan
from parsetrail.core.resolution_decisions import ResolutionDecision, ResolutionGroup
from parsetrail.gui import transfer_workspace as module
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.transfer_resolution_dialogs import TransferChangeManifest, TransferGroupReview
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialogButtonBox, QWidget

from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .scoped_preferences_helpers import isolated_preferences


def synthetic_plan():
    def side(key, name, direction, amount=12345):
        return ResolutionItem(
            key,
            "raw",
            (key[4:],),
            "a" * 64,
            key,
            name,
            "2026-01-15",
            amount,
            direction,
            "unposted",
            "Reviewed transfer designation",
            key + "-v1",
            date_provenance="observed",
        )

    sides = (
        side("row:out", "Everyday checking with a deliberately long recognizable account label", "outgoing"),
        side("row:in", "Savings with another deliberately long recognizable account label", "incoming"),
        side("row:alone", "Isolated transfer designation", "outgoing", 999),
    )
    pair = ResolutionCandidate(sides[0].id, sides[1].id, 0, True)
    ready = ResolutionGroup(
        "ready",
        (sides[0].id, sides[1].id),
        ((pair.outgoing_id, pair.incoming_id),),
        ((pair.outgoing_id, pair.incoming_id),),
        (),
        "ready",
        "Unique full-group proposal",
        "b" * 64,
    )
    waiting = ResolutionGroup(
        "waiting", (sides[2].id,), (), (), (), "waiting", "Other statement is unavailable", "c" * 64
    )
    snapshot = ResolutionSnapshot(sides, (pair,), (), "d" * 64, pending_raw_item_ids=tuple(side.id for side in sides))
    return ResolutionPlan(
        snapshot,
        (pair,),
        (),
        (sides[2].id,),
        "e" * 64,
        Preferences(),
        "f" * 64,
        (ready, waiting),
        (pair,),
        waiting_item_ids=(sides[2].id,),
    )


@pytest.fixture
def hub(qtbot, tmp_path, monkeypatch, journey_artifacts):
    assert journey_artifacts.is_dir()  # Resolve the working font before constructing widgets.
    requests = []
    monkeypatch.setattr(module, "ProfileJobs", lambda parent, profile: ProfileJobs(parent, profile, _file_only=True))
    monkeypatch.setattr(
        ProfileJobs, "submit", lambda self, key, command, **kwargs: requests.append((key, command, kwargs))
    )
    preferences = Preferences()
    workspace = SimpleNamespace(
        profile_path=tmp_path / "synthetic.db",
        preferences=lambda: preferences,
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    view = module.TransferWorkspace(workspace)
    qtbot.addWidget(view)
    view._completed("snapshot", (synthetic_plan(), {}))
    yield view, requests
    assert view.shutdown()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_selected_activity_handoff_remains_visible_through_busy_cancel_and_no_match(
    hub, qtbot, qapp, monkeypatch, journey_artifacts, size
):
    view, requests = hub
    view.resize(*size)
    view.show()
    view.focus_row("alone", context="Synthetic lender · 2026-01-15 · 9.99", source_sha256="a" * 64)
    assert view.back_to_activity.text() == "Back to source review"
    assert view.tabs.currentIndex() == 2 and view._current().row_ids == ("alone",)
    assert "No eligible counterpart" in view.handoff_label.text()
    assert "not recorded" in view.handoff_label.text()
    assert not view._included_pairs
    returned = []
    view.source_requested.connect(lambda source, row: returned.append((source, row)))
    with monkeypatch.context() as busy:
        busy.setattr(ProfileJobs, "pending", property(lambda self: True))
        view._busy(True)
        assert view.preparation_bar.isVisible() and view.preparation_bar.maximum() == 0
        assert "Checking counterparts" in view.handoff_label.text()
        assert "across the profile" in view.handoff_label.text()
        assert view.back_to_activity.isEnabled()
        JourneyArtifacts(journey_artifacts, qapp, size).capture("selected-activity-transfer-preparation", view)
    monkeypatch.setattr(view.jobs, "cancel_reads", lambda: True)
    view._cancel_preparation()
    view._busy(False)
    assert "cancelled" in view.handoff_label.text() and "retained" in view.handoff_label.text()
    assert view._handoff_row == "alone" and not view.preparation_bar.isVisible()
    view._completed("snapshot", (synthetic_plan(), {}))
    assert view._current().row_ids == ("alone",) and "No eligible counterpart" in view.handoff_label.text()
    view.back_to_activity.setFocus()
    qtbot.keyClick(view.back_to_activity, Qt.Key_Space)
    assert returned == [("a" * 64, "alone")]
    assert all(not kwargs.get("write") for _key, _command, kwargs in requests)
    JourneyArtifacts(journey_artifacts, qapp, size).capture("selected-activity-no-counterpart", view)


def test_missing_handoff_target_never_selects_an_unrelated_waiting_side(hub):
    view, _requests = hub
    view.focus_row("missing-row", context="Selected loan payment", source_sha256="b" * 64)
    assert view.tabs.currentIndex() == 2 and view._current() is None
    assert "not in the prepared results" in view.handoff_label.text()
    view._focus_row = "missing-row"
    view._completed("snapshot", (synthetic_plan(), {}))
    assert view._current() is None and view._handoff_row == "missing-row"


def test_handoff_context_is_present_before_the_initial_preparation(qtbot, tmp_path, monkeypatch):
    checked = []
    monkeypatch.setattr(module, "ProfileJobs", lambda parent, profile: ProfileJobs(parent, profile, _file_only=True))

    def initial_read(jobs, key, _command, **kwargs):
        view = jobs.parent()
        assert view._handoff_row == "selected-payment"
        assert "Synthetic lender" in view.handoff_label.text()
        assert "2026-01-15" in view.handoff_label.text()
        assert view._handoff_source == "a" * 64 and not kwargs.get("write")
        checked.append(key)

    monkeypatch.setattr(ProfileJobs, "submit", initial_read)
    view = module.TransferWorkspace(
        SimpleNamespace(profile_path=tmp_path / "handoff.db", preferences=Preferences),
        focus_row_id="selected-payment",
        focus_context="Synthetic lender · 2026-01-15 · 100.00",
        focus_source="a" * 64,
    )
    qtbot.addWidget(view)
    assert checked == ["snapshot"]
    assert view.shutdown()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)], ids=["900", "1280"])
def test_pending_pair_is_explicit_and_isolated_designation_is_discoverable(hub, qtbot, qapp, journey_artifacts, size):
    view, requests = hub
    view.resize(*size)
    view.show()
    qapp.processEvents()
    assert view.width() == size[0], [
        (type(widget).__name__, getattr(widget, "text", lambda: "")(), widget.minimumSizeHint().width())
        for widget in view.findChildren(QWidget)
        if widget.minimumSizeHint().width() > size[0] - 80
    ]
    assert not view._included_pairs and not view.batch_button.isEnabled()
    assert "All statement dates" in view.scope_label.text() and "7 days" in view.scope_label.text()
    assert view.ready_table.rowCount() == 1
    assert view.ready_table.item(0, 4).text() == "Record both sides + match"
    view.ready_table.setCurrentCell(0, 1)
    view.ready_table.setFocus()
    qtbot.keyClick(view.ready_table, Qt.Key_Space)
    assert view._included_pairs == {("row:out", "row:in")} and view.batch_button.isEnabled()
    view.ready_table.selectRow(0)
    with qtbot.waitSignal(view.source_requested) as emitted:
        view.ready_counterpart_button.click()
    assert emitted.args == ["a" * 64, "in"]
    JourneyArtifacts(journey_artifacts, qapp, size).capture("proposed-pending-pair", view)
    view.tabs.setCurrentIndex(2)
    assert view.table.rowCount() == 1 and view._current().id == "row:alone"
    assert "not recorded" in view.table.item(0, 4).text()
    assert "Other statement" in view.table.item(0, 4).text()
    JourneyArtifacts(journey_artifacts, qapp, size).capture("isolated-pending-designation", view)
    assert len(requests) == 1  # Initial read only; all inclusion and navigation is local.


def test_refresh_keeps_only_explicit_unchanged_proposals_and_never_includes_new(hub):
    view, _requests = hub
    view.ready_table.item(0, 0).setCheckState(Qt.Checked)
    before = set(view._included_pairs)
    view._completed("snapshot", (view.plan, {}))
    assert view._included_pairs == before
    changed = replace(view.plan, groups=(replace(view.plan.groups[0], evidence_sha256="1" * 64), view.plan.groups[1]))
    view._completed("snapshot", (changed, {}))
    assert not view._included_pairs and not view.batch_button.isEnabled()
    assert "changed" in view.status.text()


def test_review_all_captures_exact_set_and_cancel_keeps_it(hub, qtbot):
    view, requests = hub
    view.show()
    view.review_all_button.click()
    key, command, _kwargs = requests[-1]
    assert key == "batch_preview" and command.method == "preview_transfer_resolution_changes"
    assert command.args[1] == (("row:out", "row:in"),)
    preview = SimpleNamespace(
        plan=view.plan,
        pairs=view.plan.proposed_pairs,
        manual_pairs=(),
        withdraw_links=(),
        retained_links=(),
        added_movements=(),
        waiting_item_ids=("row:alone",),
        reason="Reviewed",
        keep_group_ids=(),
        pin_link_ids=(),
        unpin_link_ids=(),
        new_entry_count=0,
    )
    steps = ModalSteps(qtbot)
    steps.arm(
        (
            TransferChangeManifest,
            lambda dialog: dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel).click(),
        )
    )
    view._confirm_batch(preview)
    steps.finish()
    assert view._included_pairs == {("row:out", "row:in")} and "cancelled" in view.status.text()
    assert all(not kwargs.get("write") for _key, _command, kwargs in requests)


@pytest.mark.parametrize("sort_column", [0, 3], ids=["inclusion", "amount"])
def test_review_all_and_clear_preserve_populated_table_and_exact_selection(hub, qapp, sort_column, journey_artifacts):
    view, requests = hub
    base = view.plan
    items, pairs, groups = [], [], []
    for index in range(385):
        sides = tuple(
            replace(side, id=f"row:{direction}-{index}", row_ids=(f"{direction}-{index}",), gross_minor=100 + index)
            for side, direction in zip(base.snapshot.items[:2], ("out", "in"), strict=True)
        )
        key = tuple(side.id for side in sides)
        items.extend(sides)
        pairs.append(ResolutionCandidate(*key, 0, True))
        groups.append(
            replace(
                base.groups[0], group_id=f"ready-{index}", item_ids=key, candidate_keys=(key,), proposed_keys=(key,)
            )
        )
    plan = replace(
        base,
        snapshot=replace(base.snapshot, items=tuple(items), candidates=tuple(pairs)),
        ready_pairs=tuple(pairs),
        proposed_pairs=tuple(pairs),
        groups=tuple(groups),
        missing_item_ids=(),
        waiting_item_ids=(),
    )
    view._completed("snapshot", (plan, {}))
    view.resize(900, 672)
    view.show()
    qapp.processEvents()
    table = view.ready_table
    table.sortItems(sort_column, Qt.DescendingOrder)
    table.setCurrentCell(130, 1)
    table.selectRow(130)
    table.scrollToItem(table.item(130, 1), module.QAbstractItemView.PositionAtCenter)
    qapp.processEvents()
    cells = tuple(tuple(table.item(row, column) for column in range(5)) for row in range(table.rowCount()))
    selected_key = table.item(table.currentRow(), 0).data(Qt.UserRole)
    scroll = table.verticalScrollBar().value()
    assert scroll > 0
    expected = {(pair.outgoing_id, pair.incoming_id) for pair in pairs}

    for include in (True, False):
        if include:
            view.review_all_button.click()
            assert requests[-1][0] == "batch_preview"
            assert requests[-1][1].args[1] == tuple(sorted(expected))
            assert view._included_pairs == expected
            assert set(view._selection_identities) == expected
        else:
            view.clear_button.click()
            assert not view._included_pairs and not view._selection_identities
            assert not view.batch_button.isEnabled()
        qapp.processEvents()
        if include and sort_column == 3:
            JourneyArtifacts(journey_artifacts, qapp, (900, 672)).capture("385-pairs-included-in-place", view)
        assert table.isSortingEnabled() and not table.signalsBlocked()
        assert table.horizontalHeader().sortIndicatorSection() == sort_column
        assert table.horizontalHeader().sortIndicatorOrder() == Qt.DescendingOrder
        assert table.item(table.currentRow(), 0).data(Qt.UserRole) == selected_key
        assert table.selectionModel().selectedRows()
        assert table.verticalScrollBar().value() == scroll
        for row, previous in enumerate(cells):
            assert all(table.item(row, column) is cell for column, cell in enumerate(previous))
            assert table.item(row, 0).checkState() == (Qt.Checked if include else Qt.Unchecked)
    assert all(not kwargs.get("write") for _key, _command, kwargs in requests)


def test_clear_choices_removes_manual_alternative_from_visible_membership(hub):
    view, _requests = hub
    base = view.plan
    left = replace(base.snapshot.items[0], id="row:manual-out", row_ids=("manual-out",))
    right = replace(base.snapshot.items[1], id="row:manual-in", row_ids=("manual-in",))
    key = left.id, right.id
    manual = ResolutionCandidate(*key, 0, False)
    plan = replace(
        base,
        snapshot=replace(
            base.snapshot, items=(*base.snapshot.items, left, right), candidates=(*base.snapshot.candidates, manual)
        ),
    )
    view._completed("snapshot", (plan, {}))
    view._manual_pairs.add(key)
    view._included_pairs.add(key)
    view._render_prepared()
    assert view.ready_table.rowCount() == 2
    view.clear_button.click()
    assert view.ready_table.rowCount() == 1
    assert view.ready_table.item(0, 0).data(Qt.UserRole) == ("row:out", "row:in")
    assert not view._included_pairs and not view._manual_pairs


def test_group_selection_stages_without_mutation_and_exposes_manual_qualification(hub, qtbot):
    view, requests = hub
    pair = replace(view.plan.snapshot.candidates[0], automatic=False)
    group = replace(
        view.plan.groups[0], status="conflict", proposed_keys=(), explanation="Explicit manual choice required"
    )
    plan = replace(
        view.plan,
        snapshot=replace(view.snapshot, candidates=(pair,)),
        groups=(group, view.plan.groups[1]),
        proposed_pairs=(),
        waiting_item_ids=("row:out", "row:in", "row:alone"),
    )
    view._completed("snapshot", (plan, {}))
    view.tabs.setCurrentIndex(1)
    view.show()
    assert view.group_table.rowCount() == 1
    steps = ModalSteps(qtbot)

    def stage(dialog):
        assert "unreviewed source, manual choice" in dialog.alternative_table.item(0, 3).text()
        dialog.alternative_table.item(0, 0).setCheckState(Qt.Checked)
        dialog.stage_button.click()

    steps.arm((TransferGroupReview, stage))
    view.group_button.click()
    steps.finish()
    assert view._included_pairs == {("row:out", "row:in")} and view._manual_pairs == view._included_pairs
    assert len(requests) == 1
    assert "staged" in view.status.text()


def challenged_plan():
    plan = synthetic_plan()
    outgoing = replace(plan.snapshot.items[0], id="posted:out", status="matched", kind="transfer")
    incoming = replace(plan.snapshot.items[1], id="posted:in", status="matched", kind="transfer")
    newer = replace(
        plan.snapshot.items[2],
        id="row:newer",
        row_ids=("newer",),
        direction="incoming",
        gross_minor=12345,
        account_name="Later imported counterpart",
    )
    current = ResolutionLink(
        "saved-match", outgoing.id, incoming.id, "Original reviewed match", "v1", "active", "2026-01-20"
    )
    old_pair = ResolutionCandidate(outgoing.id, incoming.id, 2, True)
    new_pair = ResolutionCandidate(outgoing.id, newer.id, 0, True)
    keys = tuple((pair.outgoing_id, pair.incoming_id) for pair in (old_pair, new_pair))
    group = ResolutionGroup(
        "challenge",
        (outgoing.id, incoming.id, newer.id),
        keys,
        (keys[1],),
        (current.link_id,),
        "attention",
        "Later evidence proposes a closer counterpart. The current match stays saved.",
        "2" * 64,
        True,
    )
    decision = ResolutionDecision(current.link_id, "automatic", False, 1, "decision-v1", "3" * 64)
    snapshot = replace(
        plan.snapshot,
        items=(outgoing, incoming, newer),
        candidates=(old_pair, new_pair),
        links=(current,),
        pending_raw_item_ids=(newer.id,),
    )
    return replace(
        plan,
        snapshot=snapshot,
        ready_pairs=(),
        conflicts=(old_pair, new_pair),
        groups=(group,),
        proposed_pairs=(new_pair,),
        decisions=(decision,),
        waiting_item_ids=(),
    )


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)], ids=["900", "1280"])
def test_complete_group_replacement_requires_explicit_withdrawal_and_manifest_enumerates_effects(
    hub, qtbot, qapp, journey_artifacts, size
):
    view, requests = hub
    plan = challenged_plan()
    view._completed("snapshot", (plan, {}))
    view.resize(*size)
    view.tabs.setCurrentIndex(1)
    view.show()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("later-evidence-current-match-retained", view)
    steps = ModalSteps(qtbot)

    def replace_group(dialog):
        assert dialog.current_table.rowCount() == 1 and dialog.alternative_table.rowCount() == 1
        assert "Automatic" in dialog.current_table.item(0, 3).text()
        dialog.alternative_table.item(0, 0).setCheckState(Qt.Checked)
        dialog.stage_button.click()
        assert dialog.isVisible() and "Explicitly".lower() in dialog.notice.text().lower()
        dialog.current_table.item(0, 0).setCheckState(Qt.Checked)
        artifacts.capture("whole-group-explicit-replacement", dialog)
        dialog.stage_button.click()

    steps.arm((TransferGroupReview, replace_group))
    view.group_button.click()
    steps.finish()
    assert view._withdraw_links == {"saved-match"} and view._included_pairs == {("posted:out", "row:newer")}
    assert len(requests) == 1
    view._preview_batch()
    assert requests[-1][1].kwargs["withdraw_link_ids"] == ("saved-match",)
    new_side = plan.snapshot.items[2]
    movement = SimpleNamespace(
        account_name=new_side.account_name, posting_date=new_side.posting_date, amount_minor=12345
    )
    preview = SimpleNamespace(
        plan=plan,
        pairs=plan.proposed_pairs,
        manual_pairs=(),
        withdraw_links=plan.snapshot.links,
        retained_links=(),
        added_movements=(movement,),
        waiting_item_ids=("posted:in",),
        reason="Replace after inspecting later evidence",
        keep_group_ids=(),
        pin_link_ids=(),
        unpin_link_ids=(),
        new_entry_count=1,
    )
    dialog = TransferChangeManifest(preview, view)
    qtbot.addWidget(dialog)
    dialog.show()
    text = dialog.details.toPlainText()
    assert "1 withdrawn match" in dialog.findChildren(module.QLabel)[0].text()
    assert "Record one side + match" in text and "Sides left waiting" in text
    assert "Savings with another" in text and "New source-side records against clearing" in text
    artifacts.capture("exact-replacement-confirmation", dialog)
    dialog.reject()
    dialog.deleteLater()


def test_numeric_sort_preserves_exact_checked_identity_and_original_target(hub, qtbot):
    view, _requests = hub
    first = view.plan.snapshot.items[0]
    left = replace(first, id="row:small-out", row_ids=("small-out",), gross_minor=999)
    right = replace(first, id="row:small-in", row_ids=("small-in",), direction="incoming", gross_minor=999)
    pair = ResolutionCandidate(left.id, right.id, 0, True)
    group = ResolutionGroup(
        "small", (left.id, right.id), ((left.id, right.id),), ((left.id, right.id),), (), "ready", "Ready", "4" * 64
    )
    plan = replace(
        view.plan,
        snapshot=replace(
            view.snapshot, items=(*view.snapshot.items, left, right), candidates=(*view.snapshot.candidates, pair)
        ),
        groups=(*view.plan.groups, group),
        proposed_pairs=(*view.plan.proposed_pairs, pair),
    )
    view._completed("snapshot", (plan, {}))
    view.ready_table.sortItems(3, Qt.AscendingOrder)
    assert view.ready_table.item(0, 3).text() == "$9.99"
    view.ready_table.item(0, 0).setCheckState(Qt.Checked)
    assert view._included_pairs == {(left.id, right.id)}
    view.ready_table.setCurrentCell(0, 1)
    with qtbot.waitSignal(view.source_requested) as emitted:
        view.ready_source_button.click()
    assert emitted.args == [left.source_sha256, "small-out"]
    view.ready_table.sortItems(3, Qt.DescendingOrder)
    assert view.ready_table.item(0, 3).text() == "$123.45"
    assert view._included_pairs == {(left.id, right.id)}


def test_protected_match_requires_separately_prepared_unpin(hub, qtbot, qapp, journey_artifacts):
    view, requests = hub
    plan = challenged_plan()
    plan = replace(
        plan,
        decisions=(replace(plan.decisions[0], protected=True, action="pin"),),
        groups=(replace(plan.groups[0], status="protected", needs_review=False),),
    )
    view._completed("snapshot", (plan, {}))
    view.tabs.setCurrentIndex(1)
    view.resize(900, 672)
    view.show()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    steps = ModalSteps(qtbot)

    def unpin(dialog):
        assert not dialog.current_table.item(0, 0).flags() & Qt.ItemIsEnabled
        assert not dialog.alternative_table.item(0, 0).flags() & Qt.ItemIsEnabled
        assert "Unpin to change" in dialog.notice.text()
        assert not dialog.stage_button.isEnabled() and dialog.unpin_button.isEnabled()
        artifacts.capture("protected-group-unpin-next-action", dialog)
        dialog.unpin_button.click()

    steps.arm((TransferGroupReview, unpin))
    view.group_button.click()
    steps.finish()
    assert view._unpin_links == {"saved-match"} and not view._withdraw_links and not view._included_pairs
    view._preview_batch()
    assert requests[-1][1].kwargs["unpin_link_ids"] == ("saved-match",)
    preview = SimpleNamespace(
        plan=plan,
        pairs=(),
        manual_pairs=(),
        withdraw_links=(),
        retained_links=plan.snapshot.links,
        added_movements=(),
        waiting_item_ids=(),
        reason="Unpin after checking originals",
        keep_group_ids=(),
        pin_link_ids=(),
        unpin_link_ids=("saved-match",),
        new_entry_count=0,
    )
    dialog = TransferChangeManifest(preview, view)
    qtbot.addWidget(dialog)
    dialog.show()
    text = dialog.details.toPlainText()
    assert "Unpin these saved matches" in text and "after refresh" in text
    assert plan.snapshot.items[0].account_name in text and "2026-01-15" in text
    artifacts.capture("exact-unpin-confirmation", dialog)
    dialog.reject()
    dialog.deleteLater()


def test_keep_current_stages_exact_group_without_withdrawal(hub, qtbot):
    view, requests = hub
    plan = challenged_plan()
    view._completed("snapshot", (plan, {}))
    view.tabs.setCurrentIndex(1)
    view.show()
    steps = ModalSteps(qtbot)
    steps.arm((TransferGroupReview, lambda dialog: dialog.keep_button.click()))
    view.group_button.click()
    steps.finish()
    assert view._keep_groups == {"challenge"} and not view._withdraw_links and not view._included_pairs
    view._preview_batch()
    assert requests[-1][1].kwargs["keep_group_ids"] == ("challenge",)
    assert not requests[-1][2].get("write")


def test_cancel_error_empty_and_stale_confirmation_preserve_explicit_choices(
    hub, qtbot, qapp, monkeypatch, journey_artifacts
):
    view, requests = hub
    view.resize(900, 672)
    view.show()
    view.ready_table.item(0, 0).setCheckState(Qt.Checked)
    choices = set(view._included_pairs)
    monkeypatch.setattr(view.jobs, "cancel_reads", lambda: True)
    view._cancel_preparation()
    assert view._included_pairs == choices and "retained" in view.status.text()
    view._failed("snapshot", ValueError("Synthetic preparation unavailable"))
    assert view._included_pairs == choices and not view.batch_button.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    artifacts.capture("failed-refresh-choices-retained", view)
    view._completed("snapshot", (synthetic_plan(), {}))
    preview = SimpleNamespace(
        plan=view.plan,
        pairs=view.plan.proposed_pairs,
        manual_pairs=(),
        withdraw_links=(),
        retained_links=(),
        added_movements=(),
        waiting_item_ids=(),
        reason="Checked",
        keep_group_ids=(),
        pin_link_ids=(),
        unpin_link_ids=(),
        new_entry_count=0,
    )
    steps = ModalSteps(qtbot)

    def stale(dialog):
        view.invalidate()
        dialog.confirm_button.click()

    steps.arm((TransferChangeManifest, stale))
    view._confirm_batch(preview)
    steps.finish()
    assert all(not kwargs.get("write") for _key, _command, kwargs in requests)
    assert view._included_pairs == choices and "changed" in view.status.text()
    plan = synthetic_plan()
    empty = replace(
        plan,
        snapshot=replace(plan.snapshot, items=(), candidates=(), pending_raw_item_ids=()),
        groups=(),
        ready_pairs=(),
        proposed_pairs=(),
        waiting_item_ids=(),
        missing_item_ids=(),
    )
    view._completed("snapshot", (empty, {}))
    assert not view._included_pairs and view.ready_table.rowCount() == 0
    artifacts.capture("empty-full-profile", view)


def test_assumed_accounting_date_and_long_note_are_qualified_in_manifest(hub, qtbot, qapp, journey_artifacts):
    view, _requests = hub
    plan = synthetic_plan()
    assumed = replace(plan.snapshot.items[0], date_provenance="assumed")
    plan = replace(plan, snapshot=replace(plan.snapshot, items=(assumed, *plan.snapshot.items[1:])))
    outgoing_movement = SimpleNamespace(
        account_name=assumed.account_name,
        posting_date=assumed.posting_date,
        date_provenance="assumed",
        amount_minor=-12345,
    )
    incoming = plan.snapshot.items[1]
    incoming_movement = SimpleNamespace(
        account_name=incoming.account_name,
        posting_date=incoming.posting_date,
        date_provenance=incoming.date_provenance,
        amount_minor=12345,
    )
    preview = SimpleNamespace(
        plan=plan,
        pairs=plan.proposed_pairs,
        manual_pairs=(),
        withdraw_links=(),
        retained_links=(),
        added_movements=(outgoing_movement, incoming_movement),
        waiting_item_ids=(),
        reason="Synthetic reviewed note " * 20,
        keep_group_ids=(),
        pin_link_ids=(),
        unpin_link_ids=(),
        new_entry_count=2,
    )
    dialog = TransferChangeManifest(preview, view)
    qtbot.addWidget(dialog)
    dialog.show()
    text = dialog.details.toPlainText()
    assert "Record both sides + match" in text
    assert "2 new source-side records" in dialog.findChildren(module.QLabel)[0].text()
    assert text.count("2026-01-15 (assumed)") == 2
    assert "real date" not in text and "qualified accounting date" in text and "-$123.45" in text
    JourneyArtifacts(journey_artifacts, qapp, (820, 590)).capture("assumed-date-long-note-confirmation", dialog)
    dialog.reject()
    dialog.deleteLater()


def test_loan_setup_owned_match_refusal_names_the_recovery_workflow(hub):
    view, _requests = hub
    plan = challenged_plan()  # The match is already unpinned.
    view._completed("snapshot", (plan, {}))
    view._withdraw_links.add("saved-match")
    view._failed("batch_preview", ValueError("loan_setup_withdraw_borrowing_before_match"))
    assert "Change this borrowing match in Loan setup" in view.status.text()
    assert "loan_setup_withdraw_borrowing_before_match" not in view.status.text()
    assert view._withdraw_links == {"saved-match"} and view.snapshot.links == plan.snapshot.links
    assert not view.batch_button.isEnabled()
