"""Pure occurrence and overlap descriptions for current recent-Citi channels.

These helpers classify already supplied candidates. They do not load executable
plugins, inspect files or claim parity with a retired application parser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from parsetrail.core.v2_channel_occurrences import Candidate, match_occurrences

from devtools.parser_engine_pilot.citi_authoring import DEFINITION


@dataclass(frozen=True, slots=True)
class TextDisposition:
    candidate: Candidate
    status: Literal["exact_table_occurrence", "unresolved_overlap", "text_only_candidate"]


def dispositions(table: list[Candidate], text: list[Candidate]) -> tuple[TextDisposition, ...]:
    """Match exact occurrences; never infer that a coarse-key conflict is a new row."""
    result = []
    for match in match_occurrences(DEFINITION.channel_occurrences, table, text):
        if match.status == "exact_copy":
            status = "exact_table_occurrence"
        elif match.status == "secondary_only":
            status = "text_only_candidate"
        else:
            status = "unresolved_overlap"
        result.append(TextDisposition(match.secondary, status))
    return tuple(result)


def overlap_shape(candidate: Candidate, table: list[Candidate]) -> str:
    """Describe a same-page overlap for investigation, without accepting a row."""
    peers = [
        row
        for row in table
        if row.page == candidate.page
        and (row.transaction_date, row.posting_date, row.amount_minor)
        == (candidate.transaction_date, candidate.posting_date, candidate.amount_minor)
    ]
    if len(peers) != 1:
        return "unclassified_overlap"
    description = candidate.description
    peer = peers[0].description
    if re.fullmatch(r"\d{2}/\d{2}", description):
        return "date_only_text_copy"
    if description == peer:
        return "additional_exact_occurrence"
    if description[1:] == peer or peer[1:] == description:
        return "one_character_description_difference"
    return "unclassified_overlap"
