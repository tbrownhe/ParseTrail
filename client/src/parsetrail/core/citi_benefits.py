"""Source-bound evidence for the finite older-Citi Savings Spotlight layout.

Artwork is identified by static pixels and its rendering descriptor, never by a
statement hash or account identity. Financial observations do not belong here.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from types import MappingProxyType

from pydantic import TypeAdapter

from parsetrail.core.source_evidence import PdfImage, PdfLine, PdfRegion, SourceLocation

FINGERPRINT_VERSION = "citi-image-stream-v1"
EXTRACTOR_VERSION = "citi-benefit-geometry-v1"
STATIC_CAPTION_TEMPLATES = MappingProxyType(
    {
        "935e845f61d3499a7909e4bed50c16fe06ef1e7f5b4a78bdb64d9de55f9e042e": 2,
        "a15b6bfcff8950122395fc6d6c2f085ca4897e8b1aed6a7f4ad73bc5806d1618": 3,
    }
)
MONEY = r"\$(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3})*)\.[0-9]{2}"
SHA256 = re.compile(r"[0-9a-f]{64}")
ROLES = frozenset(
    {"citi_benefit_spotlight", "citi_benefit_lifetime_total", "citi_benefit_interest", "citi_benefit_waived_fee"}
)
_LOCATION = TypeAdapter(SourceLocation)


def legacy_citi_benefit_candidate(lines) -> bool:
    """An optimization only: a plausible box never grants a source role."""
    return any(
        line.page == 1 and line.raw.find("$") >= 50 and re.fullmatch(MONEY, line.normalized) for line in lines.lines
    ) and any(line.page in (2, 3) and "CITI SIMPLICITY LIFETIME SAVINGS:" in line.raw for line in lines.lines)


@dataclass(frozen=True, slots=True)
class CitiBenefitAmount:
    role: str
    raw: str
    location: PdfLine
    line_sha256: str
    region: PdfRegion
    supporting_locations: tuple


@dataclass(frozen=True, slots=True)
class CitiBenefitEvidence:
    source_sha256: str
    amounts: tuple[CitiBenefitAmount, ...]
    extractor_version: str = EXTRACTOR_VERSION

    @classmethod
    def from_payload(cls, payload, expected_source_sha256):
        if (
            type(payload) is not dict
            or set(payload) != {"source_sha256", "extractor_version", "amounts"}
            or payload["source_sha256"] != expected_source_sha256
            or payload["extractor_version"] != EXTRACTOR_VERSION
            or type(payload["amounts"]) is not list
            or len(payload["amounts"]) > 32
        ):
            raise ValueError("invalid_citi_benefit_output")
        result = []
        for item in payload["amounts"]:
            if (
                type(item) is not dict
                or set(item) != {"role", "raw", "location", "line_sha256", "region", "supporting_locations"}
                or item["role"] not in ROLES
                or type(item["raw"]) is not str
                or re.fullmatch(MONEY, item["raw"]) is None
                or type(item["line_sha256"]) is not str
                or SHA256.fullmatch(item["line_sha256"]) is None
                or type(item["supporting_locations"]) is not list
                or not 3 <= len(item["supporting_locations"]) <= 5
            ):
                raise ValueError("invalid_citi_benefit_output")
            supports = tuple(_LOCATION.validate_json(json.dumps(value)) for value in item["supporting_locations"])
            images = tuple(value for value in supports if isinstance(value, PdfImage))
            if (
                len(images) != 1
                or not isinstance(supports[0], PdfImage)
                or images[0].fingerprint_version != FINGERPRINT_VERSION
                or images[0].sha256 not in STATIC_CAPTION_TEMPLATES
                or images[0].page != 1
                or any(not isinstance(value, (PdfImage, PdfRegion)) for value in supports)
                or len({value.model_dump_json() for value in supports}) != len(supports)
            ):
                raise ValueError("invalid_citi_benefit_output")
            location = PdfLine.model_validate_json(json.dumps(item["location"]))
            region = PdfRegion.model_validate_json(json.dumps(item["region"]))
            summary_page = STATIC_CAPTION_TEMPLATES[images[0].sha256]
            expected_page = 1 if item["role"] == "citi_benefit_spotlight" else summary_page
            if (
                location.end_line is not None
                or location.page != expected_page
                or region.page != expected_page
                or any(value.page != summary_page for value in supports[1:])
                or (item["role"] in {"citi_benefit_interest", "citi_benefit_waived_fee"} and len(supports) != 5)
                or any(
                    not (
                        0 <= value.region[0] < value.region[2] <= 612 and 0 <= value.region[1] < value.region[3] <= 792
                    )
                    for value in (region,) + supports
                )
            ):
                raise ValueError("invalid_citi_benefit_output")
            image_box = images[0].region
            if not (
                390 <= image_box[0] <= 394
                and 399 <= image_box[1] <= 409
                and 205 <= image_box[2] - image_box[0] <= 206.5
                and 139 <= image_box[3] - image_box[1] <= 140.5
            ):
                raise ValueError("invalid_citi_benefit_output")
            result.append(
                CitiBenefitAmount(
                    item["role"],
                    item["raw"],
                    location,
                    item["line_sha256"],
                    region,
                    supports,
                )
            )
        if result:
            roles = [item.role for item in result]
            if (
                roles.count("citi_benefit_spotlight") != 1
                or roles.count("citi_benefit_lifetime_total") != 1
                or len(set(roles)) != len(roles)
            ):
                raise ValueError("invalid_citi_benefit_output")
            spotlight = next(item for item in result if item.role == "citi_benefit_spotlight")
            total = next(item for item in result if item.role == "citi_benefit_lifetime_total")
            common = spotlight.supporting_locations[:3]
            if (
                spotlight.raw != total.raw
                or total.region != common[2]
                or any(item.supporting_locations[:3] != common for item in result)
            ):
                raise ValueError("invalid_citi_benefit_output")
        return cls(expected_source_sha256, tuple(result))


def classify_benefit_dispositions(dispositions, lines, benefits):
    """Relabel only complete, exactly bound source lines; retain their raw values."""
    if benefits is None:
        return dispositions
    if type(benefits) is not CitiBenefitEvidence or benefits.source_sha256 != lines.source_sha256:
        raise ValueError("citi_benefit_source_mismatch")
    index = {(line.page, line.line): line for line in lines.lines}
    grouped = {}
    for item in benefits.amounts:
        key = (item.location.page, item.location.line)
        line = index.get(key)
        if line is None or hashlib.sha256(line.raw.encode()).hexdigest() != item.line_sha256:
            raise ValueError("citi_benefit_line_mismatch")
        grouped.setdefault(key, []).append(item)
    result = []
    for disposition in dispositions:
        if not isinstance(disposition.location, PdfLine):
            result.append(disposition)
            continue
        key = (disposition.location.page, disposition.location.line)
        candidates = grouped.get(key, ())
        if disposition.code != "unclassified_monetary_line" or len(candidates) != 1:
            result.append(disposition)
            continue
        item = candidates[0]
        raw = " ".join(index[key].raw.split())
        grammar = {
            "citi_benefit_spotlight": MONEY,
            "citi_benefit_lifetime_total": MONEY,
            "citi_benefit_interest": rf"Interest:\s*{MONEY}",
            "citi_benefit_waived_fee": rf"(?:Fees charged\s+)?No Late Fee:\s*{MONEY}",
        }[item.role]
        if re.fullmatch(grammar, raw, re.I) is None or re.findall(MONEY, raw) != [item.raw]:
            result.append(disposition)
            continue
        supports = tuple(
            {value.model_dump_json(): value for value in (item.region,) + item.supporting_locations}.values()
        )
        result.append(disposition.model_copy(update={"code": item.role, "supporting_locations": supports}))
    return tuple(result)
