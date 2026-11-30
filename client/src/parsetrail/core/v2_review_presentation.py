"""Profile-owned review presentation, independent of financial and tag authority."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass

COLUMN_IDS = (
    "date",
    "description",
    "source_amount",
    "review_choice",
    "account",
    "tags",
    "kind",
    "state",
    "source_date",
    "posting_date",
)
VIEW_FAMILIES = ("profile", "statement")
OPTIONAL_COLUMN_IDS = ("kind", "state", "source_date", "posting_date")
REQUIRED_COLUMN_IDS = ("date", "description")
DEFAULT_COLUMN_ORDER = COLUMN_IDS
DEFAULT_HIDDEN = OPTIONAL_COLUMN_IDS


@dataclass(frozen=True)
class ReviewColumnLayout:
    family: str
    order: tuple[str, ...] = COLUMN_IDS
    hidden: tuple[str, ...] = OPTIONAL_COLUMN_IDS
    widths: tuple[tuple[str, int], ...] = ()
    sort_column: str = "date"
    sort_descending: bool = False


@dataclass(frozen=True)
class KindColorOverride:
    kind_id: int
    color: str | None


@dataclass(frozen=True)
class ReviewPresentationPatch:
    layouts: tuple[ReviewColumnLayout, ...] = ()
    show_kind_names: bool | None = None
    kind_colors: tuple[KindColorOverride, ...] = ()


@dataclass(frozen=True)
class ReviewPresentationSnapshot:
    profile_id: str
    revision: int
    basis_sha256: str
    layouts: tuple[ReviewColumnLayout, ...]
    show_kind_names: bool
    kind_colors: tuple[KindColorOverride, ...]

    def layout(self, family):
        return next(item for item in self.layouts if item.family == family)


def default_layout(family):
    if family not in VIEW_FAMILIES:
        raise ValueError("review_presentation_family_invalid")
    return ReviewColumnLayout(family)


def _error(code):
    from parsetrail.core.v2_profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _column_tuple(values):
    if type(values) is not tuple or any(type(value) is not str or value not in COLUMN_IDS for value in values):
        raise _error("review_presentation_columns_invalid")
    if len(values) != len(set(values)):
        raise _error("review_presentation_columns_invalid")
    return values


def canonical_layout(layout):
    if type(layout) is not ReviewColumnLayout or type(layout.family) is not str or layout.family not in VIEW_FAMILIES:
        raise _error("review_presentation_family_invalid")
    order = _column_tuple(layout.order)
    hidden = _column_tuple(layout.hidden)
    if set(order) != set(COLUMN_IDS) or set(hidden).intersection(REQUIRED_COLUMN_IDS):
        raise _error("review_presentation_columns_invalid")
    if type(layout.widths) is not tuple:
        raise _error("review_presentation_width_invalid")
    widths = {}
    for item in layout.widths:
        if (
            type(item) is not tuple
            or len(item) != 2
            or type(item[0]) is not str
            or item[0] not in COLUMN_IDS
            or type(item[1]) is not int
            or not 24 <= item[1] <= 4096
            or item[0] in widths
        ):
            raise _error("review_presentation_width_invalid")
        widths[item[0]] = item[1]
    if (
        type(layout.sort_column) is not str
        or layout.sort_column not in COLUMN_IDS
        or type(layout.sort_descending) is not bool
    ):
        raise _error("review_presentation_sort_invalid")
    return ReviewColumnLayout(
        layout.family,
        order,
        tuple(i for i in COLUMN_IDS if i in hidden),
        tuple((i, widths[i]) for i in COLUMN_IDS if i in widths),
        layout.sort_column,
        layout.sort_descending,
    )


def _decode_layout(family, payload):
    try:
        raw = json.loads(payload)
        if (
            type(raw) is not dict
            or set(raw) != {"family", "order", "hidden", "widths", "sort_column", "sort_descending"}
            or raw["family"] != family
        ):
            raise ValueError
        if any(type(raw[key]) is not list for key in ("order", "hidden", "widths")):
            raise ValueError
        value = canonical_layout(
            ReviewColumnLayout(
                family,
                tuple(raw["order"]),
                tuple(raw["hidden"]),
                tuple(tuple(item) for item in raw["widths"]),
                raw["sort_column"],
                raw["sort_descending"],
            )
        )
        if _json(asdict(value)) != payload:
            raise ValueError
        return value
    except (ValueError, TypeError, KeyError, RecursionError):
        raise _error("review_presentation_integrity") from None


def _canonical_color(override):
    if (
        type(override) is not KindColorOverride
        or type(override.kind_id) is not int
        or not 0 < override.kind_id <= 2**63 - 1
    ):
        raise _error("review_presentation_kind_invalid")
    color = override.color
    if color is not None:
        if type(color) is not str or re.fullmatch(r"#[0-9a-fA-F]{6}", color) is None:
            raise _error("review_presentation_color_invalid")
        color = color.upper()
    return KindColorOverride(override.kind_id, color)


def seed(connection):
    connection.execute("INSERT INTO ReviewPresentationState VALUES (1,0,0)")
    connection.executemany(
        "INSERT INTO ReviewColumnLayouts VALUES (?,?)",
        ((family, _json(asdict(default_layout(family)))) for family in VIEW_FAMILIES),
    )


def snapshot(store):
    connection = store.connection
    state = connection.execute("SELECT singleton,revision,show_kind_names FROM ReviewPresentationState").fetchall()
    if (
        len(state) != 1
        or state[0][0] != 1
        or type(state[0][1]) is not int
        or state[0][1] < 0
        or state[0][2] not in (0, 1)
    ):
        raise _error("review_presentation_integrity")
    rows = connection.execute("SELECT family,payload FROM ReviewColumnLayouts ORDER BY family").fetchall()
    if tuple(row[0] for row in rows) != tuple(sorted(VIEW_FAMILIES)):
        raise _error("review_presentation_integrity")
    by_family = {family: _decode_layout(family, payload) for family, payload in rows}
    layouts = tuple(by_family[family] for family in VIEW_FAMILIES)
    colors = []
    for identifier, color, owner in connection.execute(
        "SELECT c.kind_id,c.color,k.id FROM TagKindColorOverrides c LEFT JOIN TagKinds k ON k.id=c.kind_id ORDER BY c.kind_id"
    ):
        value = _canonical_color(KindColorOverride(identifier, color))
        if owner is None or color is None or value.color != color:
            raise _error("review_presentation_integrity")
        colors.append(value)
    profile = store.profile_identity()
    revision, show_names = state[0][1], bool(state[0][2])
    basis = hashlib.sha256(
        _json(
            (
                profile,
                revision,
                tuple(asdict(value) for value in layouts),
                show_names,
                tuple(asdict(value) for value in colors),
            )
        ).encode()
    ).hexdigest()
    return ReviewPresentationSnapshot(profile, revision, basis, layouts, show_names, tuple(colors))


def patch(store, changes, *, expected_basis_sha256):
    if (
        type(changes) is not ReviewPresentationPatch
        or type(changes.layouts) is not tuple
        or type(changes.kind_colors) is not tuple
    ):
        raise _error("review_presentation_patch_invalid")
    if changes.show_kind_names is not None and type(changes.show_kind_names) is not bool:
        raise _error("review_presentation_patch_invalid")
    layouts = tuple(canonical_layout(layout) for layout in changes.layouts)
    colors = tuple(_canonical_color(value) for value in changes.kind_colors)
    if len({layout.family for layout in layouts}) != len(layouts) or len({value.kind_id for value in colors}) != len(
        colors
    ):
        raise _error("review_presentation_patch_invalid")
    current = snapshot(store)
    if type(expected_basis_sha256) is not str or expected_basis_sha256 != current.basis_sha256:
        raise _error("review_presentation_stale")
    if colors:
        known = {
            identifier
            for (identifier,) in store.connection.execute(
                "SELECT id FROM TagKinds WHERE id IN (SELECT value FROM json_each(?))",
                (_json(tuple(value.kind_id for value in colors)),),
            )
        }
        if known != {value.kind_id for value in colors}:
            raise _error("review_presentation_kind_missing")
    # Validate the complete patch before its first write. The caller owns one
    # transaction covering layouts, labels, colors and presentation revision.
    for layout in layouts:
        if layout != current.layout(layout.family):
            store.connection.execute(
                "UPDATE ReviewColumnLayouts SET payload=? WHERE family=?", (_json(asdict(layout)), layout.family)
            )
    if changes.show_kind_names is not None and changes.show_kind_names != current.show_kind_names:
        store.connection.execute(
            "UPDATE ReviewPresentationState SET show_kind_names=? WHERE singleton=1", (int(changes.show_kind_names),)
        )
    old_colors = {value.kind_id: value.color for value in current.kind_colors}
    for value in colors:
        if value.color == old_colors.get(value.kind_id):
            continue
        if value.color is None:
            store.connection.execute("DELETE FROM TagKindColorOverrides WHERE kind_id=?", (value.kind_id,))
        else:
            store.connection.execute(
                "INSERT INTO TagKindColorOverrides VALUES (?,?) ON CONFLICT(kind_id) DO UPDATE SET color=excluded.color",
                (value.kind_id, value.color),
            )
    return snapshot(store)
