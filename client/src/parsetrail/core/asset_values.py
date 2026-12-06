"""Durable independent valuation observations, separate from ownership and journals."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, DecimalException, localcontext

from parsetrail.core.loan_payments import digest
from parsetrail.core.read_indexes import snapshot_read
from parsetrail.core.resolution import error, now, reason_text
from parsetrail.core.storage_ids import digest_bytes, entity_ids
from parsetrail.core.transactions import transaction_scope


@dataclass(frozen=True)
class TangibleAssetValueRevision:
    revision_id: int
    observation_id: int
    account_id: str
    value_date: date
    amount_minor: int
    annual_rate_basis_points: int | None
    reason: str
    version: str
    created_at: str
    status: str
    prior_revision_id: int | None
    provenance: str
    eligible: bool = True


@dataclass(frozen=True)
class TangibleAssetValueAction:
    action_id: int
    observation_id: int
    prior_revision_id: int | None
    replacement_revision_id: int | None
    action: str
    reason: str
    version: str
    created_at: str
    request_id: str


@dataclass(frozen=True)
class TangibleAssetValueObservation:
    observation_id: int
    account_id: str
    account_name: str
    current_revision_id: int | None
    status: str
    revisions: tuple[TangibleAssetValueRevision, ...]
    eligible: bool
    qualification: str
    valuation_review_required: bool = False


@dataclass(frozen=True)
class TangibleAssetValueHistorySnapshot:
    account_id: str | None
    as_of: date
    profile_revision: int
    proof_sha256: str
    observations: tuple[TangibleAssetValueObservation, ...]
    actions: tuple[TangibleAssetValueAction, ...]
    qualification: str = ""


@dataclass(frozen=True)
class TangibleAssetValuePreview:
    history: TangibleAssetValueHistorySnapshot
    action: str
    observation_id: int | None
    expected_revision_id: int | None
    expected_version: str | None
    before: object | None
    after: object | None
    qualification: str
    before_valuation_review_required: bool = False
    after_valuation_review_required: bool = False


def _request_hash(action, account, observation, prior, version, day, amount, rate, reason, revision, proof, request_id):
    return digest(
        [action, account, observation, prior, version, day, amount, rate, reason, revision, proof, request_id]
    )


@snapshot_read
def _state(store):
    """Admit every original point and action, without consulting mutable ownership."""
    from parsetrail.core.origination import value_history

    points = {row[0]: row for row in value_history(store)}
    rows = store.connection.execute(
        "SELECT action_id,observation_revision_id,prior_revision_id,replacement_revision_id,action,reason,"
        "lower(hex(expected_version)),expected_profile_revision,lower(hex(expected_history_sha256)),"
        "request_id,lower(hex(request_sha256)),lower(hex(record_sha256)),created_at "
        "FROM TangibleAssetValueActions ORDER BY action_id"
    ).fetchall()
    heads, roots, predecessors, actions = {}, {number: number for number in points}, {}, []
    replacements, added = set(), set()
    for row in rows:
        (
            number,
            root,
            prior,
            replacement,
            kind,
            reason,
            version,
            revision,
            proof,
            request_id,
            request,
            checksum,
            created,
        ) = row
        try:
            if (
                type(number) is not int
                or number <= 0
                or root not in points
                or type(revision) is not int
                or revision < 0
                or type(request_id) is not str
                or not 0 < len(request_id) <= 200
                or not re.fullmatch(r"[0-9a-f]{64}", proof)
                or reason_text(reason) != reason
                or checksum != digest([*row[:-2], created])
                or root in replacements
            ):
                raise ValueError
            current = heads.get(root, root)
            if kind == "add":
                if (
                    prior is not None
                    or replacement != root
                    or version != ""
                    or root in heads
                    or root in added
                    or points[root][5] != reason
                ):
                    raise ValueError
                added.add(root)
            elif kind in {"correct", "withdraw"}:
                if prior != current or prior is None or roots.get(prior) != root or version != points[prior][6]:
                    raise ValueError
                if kind == "correct":
                    if (
                        replacement not in points
                        or replacement <= prior
                        or replacement in replacements
                        or replacement in heads
                        or points[replacement][1] != points[root][1]
                        or points[replacement][5] != reason
                    ):
                        raise ValueError
                    replacements.add(replacement)
                    roots[replacement] = root
                    predecessors[replacement] = prior
                elif replacement is not None:
                    raise ValueError
            else:
                raise ValueError
            value = points[replacement] if replacement is not None else None
            expected = _request_hash(
                kind,
                points[root][1],
                None if kind == "add" else root,
                prior,
                version or None,
                value[2] if value else None,
                value[3] if value else None,
                value[4] if value else None,
                reason,
                revision,
                proof,
                request_id,
            )
            if expected != request:
                raise ValueError
        except (ValueError, TypeError, KeyError):
            raise error("tangible_asset_value_action_integrity") from None
        heads[root] = replacement
        actions.append(
            TangibleAssetValueAction(number, root, prior, replacement, kind, reason, checksum, created, request_id)
        )
    return (
        points,
        roots,
        {root: heads.get(root, root) for root in points if root not in replacements},
        predecessors,
        tuple(actions),
    )


def active_value_history(store):
    """Chain-active immutable points. Gift eligibility is a separate provenance filter."""
    points, _roots, heads, _prior, _actions = _state(store)
    active = {number for number in heads.values() if number is not None}
    return tuple(row for number, row in points.items() if number in active)


def excluded_value_revisions(store, gift_points, current_points):
    """A replacement cannot escape the eligibility of its original gift evidence."""
    _points, roots, _heads, _prior, _actions = _state(store)
    gift_roots = {roots[number] for number in gift_points if number in roots}
    current_roots = {roots[number] for number in current_points if number in roots}
    excluded_roots = gift_roots - current_roots
    return {number for number, root in roots.items() if root in excluded_roots}


@snapshot_read
def history_snapshot(store, account_id=None, *, as_of=None):
    from parsetrail.core.asset_dispositions import eligible_value_revisions, holding_allowed
    from parsetrail.core.asset_dispositions import history as event_history
    from parsetrail.core.origination import _tangible

    target = date.today() if as_of is None else as_of
    if type(target) is not date:
        raise error("tangible_asset_value_date_invalid")
    with transaction_scope(store):
        if account_id is not None:
            _tangible(store, account_id)
        points, roots, heads, prior, actions = _state(store)
        excluded = eligible_value_revisions(store)
        gift_roots = {
            roots[event.gift_value_revision_id]
            for event in event_history(store)
            if event.gift_value_revision_id in roots
        }
        grouped = {}
        tails = {}
        for number, root in roots.items():
            tails[root] = max(tails.get(root, 0), number)
        for number, point in points.items():
            if account_id is not None and point[1] != account_id:
                continue
            root = roots[number]
            head = heads[root]
            status = (
                "active" if number == head else "withdrawn" if head is None and number == tails[root] else "corrected"
            )
            grouped.setdefault(root, []).append(
                TangibleAssetValueRevision(
                    number,
                    root,
                    point[1],
                    date.fromisoformat(point[2]),
                    point[3],
                    point[4],
                    point[5],
                    point[6],
                    point[7],
                    status,
                    prior.get(number),
                    "gift" if root in gift_roots else "independent",
                    number == head and number not in excluded,
                )
            )
        from parsetrail.core.asset_acquisitions import snapshot as acquisition_snapshot

        review_accounts = set(acquisition_snapshot(store, as_of=target).valuation_review_required)
        names = dict(store.connection.execute("SELECT key,name FROM Accounts WHERE product_type='tangible_asset'"))
        observations = []
        for root, revisions in grouped.items():
            account = revisions[0].account_id
            head = heads[root]
            eligible = head is not None and head not in excluded
            qualification = (
                "Withdrawn observation; retained for history"
                if head is None
                else "Gift-linked observation excluded by the gift history"
                if head in excluded
                else "Outside confirmed ownership at the selected date; holding value unknown"
                if not holding_allowed(store, account, target)
                else "Independent valuation observation; no money is posted"
            )
            observations.append(
                TangibleAssetValueObservation(
                    root,
                    account,
                    names[account],
                    head,
                    "active" if head is not None else "withdrawn",
                    tuple(revisions),
                    eligible,
                    qualification,
                    account in review_accounts,
                )
            )
        revision = store.profile_revision()
        # Scope and generation are explicit; as-of changes no authority to mutate.
        proof = digest(["asset-value-history-1", store.profile_identity(), revision, account_id])
        selected = {item.observation_id for item in observations}
        current = (
            _effective(
                store,
                account_id,
                target,
                [points[head] for head in heads.values() if head is not None and head not in excluded],
            )
            if account_id is not None
            else None
        )
        qualification = (
            "All valuation observation history; account estimates retain their ownership and date limits"
            if account_id is None
            else "Outside confirmed ownership at the selected date; holding remains ended or unconfirmed"
            if not holding_allowed(store, account_id, target)
            else "No eligible observation on or before the selected date; value unknown"
            if current is None
            else "Annual change is missing or projection exceeds limits; estimate unknown"
            if current.estimated_minor is None
            else "Independent estimate at the selected date"
        )
        if account_id in review_accounts:
            qualification += "; purchase returns require explicit value review"
        return TangibleAssetValueHistorySnapshot(
            account_id,
            target,
            revision,
            proof,
            tuple(observations),
            tuple(item for item in actions if item.observation_id in selected),
            qualification,
        )


def _effective(store, account, target, points):
    from parsetrail.core.asset_dispositions import holding_allowed
    from parsetrail.core.origination import TangibleAssetValue, _tangible, project_tangible_value

    if not holding_allowed(store, account, target):
        return None
    eligible = [point for point in points if point[1] == account and point[2] <= target.isoformat()]
    if not eligible:
        return None
    number, account, day, amount, rate, reason, version, _created = max(eligible, key=lambda p: (p[2], p[0]))
    day = date.fromisoformat(day)
    return TangibleAssetValue(
        number,
        account,
        _tangible(store, account),
        day,
        amount,
        project_tangible_value(amount, rate, day, target),
        target,
        rate,
        reason,
        version,
    )


def preview(
    store,
    account_id,
    *,
    action,
    observation_id=None,
    value_date=None,
    amount_minor=None,
    annual_rate_basis_points=None,
    reason,
    as_of=None,
):
    from parsetrail.core.asset_dispositions import eligible_value_revisions, holding_allowed
    from parsetrail.core.origination import _value_request

    with transaction_scope(store):
        frame = history_snapshot(store, account_id, as_of=as_of)
        selected = next((item for item in frame.observations if item.observation_id == observation_id), None)
        if action not in {"add", "correct", "withdraw"} or (action == "add" and observation_id is not None):
            raise error("tangible_asset_value_action_invalid")
        if action != "add" and (selected is None or selected.current_revision_id is None):
            raise error("tangible_asset_value_target_stale")
        reason = reason_text(reason)
        if action != "withdraw":
            _value_request(store, account_id, value_date, amount_minor, annual_rate_basis_points, reason)
            _require_value_date(store, account_id, value_date)
        elif any(value is not None for value in (value_date, amount_minor, annual_rate_basis_points)):
            raise error("tangible_asset_value_action_invalid")
        excluded = eligible_value_revisions(store)
        points = [row for row in active_value_history(store) if row[0] not in excluded]
        before = _effective(store, account_id, frame.as_of, points)
        expected = selected.current_revision_id if selected else None
        version = (
            next(item.version for item in selected.revisions if item.revision_id == expected) if selected else None
        )
        if expected is not None:
            points = [row for row in points if row[0] != expected]
        if action != "withdraw" and (selected is None or selected.eligible):
            number = store.connection.execute(
                "SELECT COALESCE(MAX(revision_id),0)+1 FROM TangibleAssetValues"
            ).fetchone()[0]
            points.append(
                (number, account_id, value_date.isoformat(), amount_minor, annual_rate_basis_points, reason, "", "")
            )
        after = _effective(store, account_id, frame.as_of, points)
        qualification = (
            "Outside confirmed ownership at the selected date; holding remains ended or unconfirmed"
            if not holding_allowed(store, account_id, frame.as_of)
            else "No eligible observation on or before the selected date; value unknown"
            if after is None
            else "Annual change is missing or projection exceeds limits; estimate unknown"
            if after.estimated_minor is None
            else "Independent estimate at the selected date"
        )
        before_review = _return_review(store, account_id, frame.as_of, before)
        after_review = _return_review(
            store, account_id, frame.as_of, after, authored=after is not None and after.version == ""
        )
        if after_review:
            qualification += "; purchase returns still require explicit value review"
        return TangibleAssetValuePreview(
            frame,
            action,
            observation_id,
            expected,
            version,
            before,
            after,
            qualification + "; no journal or ownership changes",
            before_review,
            after_review,
        )


def _return_review(store, account, as_of, point, *, authored=False):
    from parsetrail.core.asset_acquisitions import _value_acknowledgements, records

    returns = [
        item
        for item in records(store)
        if item.asset_account_id == account
        and item.kind == "return"
        and item.status == "active"
        and item.accounting_date <= as_of
    ]
    if not returns:
        return False
    if point is None:
        return True
    if authored:
        return any(item.accounting_date > point.value_date for item in returns)
    acknowledged = _value_acknowledgements(store).get(point.revision_id, 0)
    sequences = dict(
        store.connection.execute(
            "SELECT j.key,f.sequence FROM JournalEntries j JOIN JournalEntryFacts f ON f.entry_id=j.entry_id"
        )
    )
    return any(item.accounting_date > point.value_date or acknowledged < sequences[item.entry_key] for item in returns)


def _require_value_date(store, account_id, value_date):
    from parsetrail.core.asset_dispositions import dispositions

    disposition = dispositions(store).get(account_id)
    if disposition is not None and value_date >= disposition.effective_date:
        raise error("asset_disposition_requires_reconsideration")


def mutate(
    store,
    account_id=None,
    *,
    action,
    observation_id=None,
    expected_revision_id=None,
    expected_version=None,
    value_date=None,
    amount_minor=None,
    annual_rate_basis_points=None,
    reason,
    expected_profile_revision,
    expected_history_sha256,
    request_id,
    cancelled=None,
):
    from parsetrail.core.asset_acquisitions import acknowledge_value
    from parsetrail.core.origination import _value_request

    def check_cancelled():
        if cancelled is not None and cancelled():
            raise error("tangible_asset_value_cancelled")

    store._require_writable()
    reason = reason_text(reason)
    if (
        type(request_id) is not str
        or not 0 < len(request_id) <= 200
        or type(expected_profile_revision) is not int
        or expected_profile_revision < 0
        or type(expected_history_sha256) is not str
        or re.fullmatch(r"[0-9a-f]{64}", expected_history_sha256) is None
    ):
        raise error("tangible_asset_value_guard_invalid")
    with store._atomic_write("asset_value_observation"):
        check_cancelled()
        points, roots, heads, _prior, actions = _state(store)
        if action != "add":
            if type(observation_id) is not int or roots.get(observation_id) != observation_id:
                raise error("tangible_asset_value_target_stale")
            account_id = points[observation_id][1]
        if action != "withdraw":
            reason = _value_request(store, account_id, value_date, amount_minor, annual_rate_basis_points, reason)
        request = _request_hash(
            action,
            account_id,
            observation_id,
            expected_revision_id,
            expected_version,
            value_date.isoformat() if type(value_date) is date else None,
            amount_minor,
            annual_rate_basis_points,
            reason,
            expected_profile_revision,
            expected_history_sha256,
            request_id,
        )
        previous = next((item for item in actions if item.request_id == request_id), None)
        if previous is not None:
            saved = store.connection.execute(
                "SELECT lower(hex(request_sha256)) FROM TangibleAssetValueActions WHERE action_id=?",
                (previous.action_id,),
            ).fetchone()[0]
            if saved != request:
                raise error("tangible_asset_value_request_conflict")
            return previous
        frame = history_snapshot(store, account_id)
        if frame.profile_revision != expected_profile_revision or frame.proof_sha256 != expected_history_sha256:
            raise error("tangible_asset_value_history_stale")
        if action not in {"add", "correct", "withdraw"}:
            raise error("tangible_asset_value_action_invalid")
        if action == "add":
            if any(value is not None for value in (observation_id, expected_revision_id, expected_version)):
                raise error("tangible_asset_value_action_invalid")
        elif (
            heads.get(observation_id) != expected_revision_id
            or expected_revision_id is None
            or type(expected_revision_id) is not int
            or points[expected_revision_id][6] != expected_version
        ):
            raise error("tangible_asset_value_target_stale")
        if action == "withdraw":
            if any(value is not None for value in (value_date, amount_minor, annual_rate_basis_points)):
                raise error("tangible_asset_value_action_invalid")
            replacement = None
        else:
            _require_value_date(store, account_id, value_date)
            replacement = store.connection.execute(
                "SELECT COALESCE(MAX(revision_id),0)+1 FROM TangibleAssetValues"
            ).fetchone()[0]
            created = now(store)
            record = (replacement, account_id, value_date.isoformat(), amount_minor, annual_rate_basis_points, reason)
            store.connection.execute(
                "INSERT INTO TangibleAssetValues VALUES (?,?,?,?,?,?,?,?)",
                (
                    replacement,
                    entity_ids(store.connection, "account", (account_id,))[account_id],
                    *record[2:],
                    digest_bytes(digest([*record, created])),
                    created,
                ),
            )
        number = store.connection.execute(
            "SELECT COALESCE(MAX(action_id),0)+1 FROM TangibleAssetValueActions"
        ).fetchone()[0]
        root = replacement if action == "add" else observation_id
        created = now(store)
        record = (
            number,
            root,
            expected_revision_id,
            replacement,
            action,
            reason,
            expected_version or "",
            expected_profile_revision,
            expected_history_sha256,
            request_id,
            request,
        )
        checksum = digest([*record, created])
        store.connection.execute(
            "INSERT INTO TangibleAssetValueActions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                *record[:6],
                digest_bytes(expected_version) if expected_version else None,
                expected_profile_revision,
                digest_bytes(expected_history_sha256),
                request_id,
                digest_bytes(request),
                digest_bytes(checksum),
                created,
            ),
        )
        check_cancelled()
        if replacement is not None:
            acknowledge_value(store, replacement)
        check_cancelled()
        # Validate the authored chain before releasing the sole atomic operation.
        return next(item for item in _state(store)[4] if item.action_id == number)


def observed_annualized_change(first, second):
    """Historical compound annual change in Decimal basis points, never an applied policy."""
    if (
        type(first) is not TangibleAssetValueRevision
        or type(second) is not TangibleAssetValueRevision
        or first.status != "active"
        or second.status != "active"
        or not first.eligible
        or not second.eligible
        or first.account_id != second.account_id
        or type(first.amount_minor) is not int
        or type(second.amount_minor) is not int
        or not 0 < first.amount_minor < 2**63
        or not 0 < second.amount_minor < 2**63
        or type(first.value_date) is not date
        or type(second.value_date) is not date
        or first.value_date >= second.value_date
    ):
        raise error("tangible_asset_value_comparison_invalid")
    try:
        with localcontext() as context:
            context.prec = 40
            years = Decimal("365.2425") / Decimal((second.value_date - first.value_date).days)
            result = ((Decimal(second.amount_minor) / Decimal(first.amount_minor)) ** years - Decimal(1)) * Decimal(
                10000
            )
            if not result.is_finite():
                raise error("tangible_asset_value_comparison_invalid")
            return result
    except DecimalException:
        raise error("tangible_asset_value_comparison_invalid") from None
