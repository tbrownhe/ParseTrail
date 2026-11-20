"""Public synthetic image/geometry and strict parent-protocol boundaries."""

from __future__ import annotations

import copy
import hashlib
import json
import zlib
from collections import Counter
from io import BytesIO

import pdfplumber
import pytest
from parsetrail.core import v2_bounded_citi_benefits as bounded
from parsetrail.core import v2_citi_benefit_worker as worker
from parsetrail.core.v2_citi_benefits import (
    EXTRACTOR_VERSION,
    FINGERPRINT_VERSION,
    STATIC_CAPTION_TEMPLATES,
    CitiBenefitEvidence,
)
from parsetrail.core.v2_worker_limits import WorkerError
from pdfminer.psparser import LIT


def valid_payload(source_sha256="a" * 64):
    """Fabricated public protocol fixture; it does not claim recognizer authority."""
    image = {
        "kind": "pdf_image",
        "page": 1,
        "ordinal": 1,
        "region": [391.92, 400.56, 597.6, 540.0],
        "fingerprint_version": FINGERPRINT_VERSION,
        "sha256": next(iter(STATIC_CAPTION_TEMPLATES)),
    }
    label = {"kind": "pdf_region", "page": 2, "region": [425.0, 397.0, 575.0, 409.0]}
    total = {"kind": "pdf_region", "page": 2, "region": [483.0, 411.0, 519.0, 423.0]}
    first = {"kind": "pdf_region", "page": 1, "region": [445.0, 489.0, 481.0, 501.0]}
    return {
        "source_sha256": source_sha256,
        "extractor_version": EXTRACTOR_VERSION,
        "amounts": [
            {
                "role": "citi_benefit_spotlight",
                "raw": "$12.00",
                "line_sha256": "b" * 64,
                "location": {"kind": "pdf_line", "page": 1, "line": 20},
                "region": first,
                "supporting_locations": [copy.deepcopy(image), copy.deepcopy(label), copy.deepcopy(total)],
            },
            {
                "role": "citi_benefit_lifetime_total",
                "raw": "$12.00",
                "line_sha256": "c" * 64,
                "location": {"kind": "pdf_line", "page": 2, "line": 20},
                "region": total,
                "supporting_locations": [copy.deepcopy(image), copy.deepcopy(label), copy.deepcopy(total)],
            },
        ],
    }


def benefit_pdf(
    *,
    summary_page=2,
    total="$12.00",
    extra_money=False,
    font_size=10,
    matrix=None,
    amount_x=445,
    extra_money_x=550,
    period_header=True,
    cover_caption=False,
    duplicate_art=False,
):
    """Generate original public pixels and PDF text; no owner artwork copied."""
    pixels = bytes((0, 0, 0, 0)) * (857 * 581)
    # A visible public marker differentiates this synthetic image from real art.
    pixels = b"\0\0\0\xff" * 857 + pixels[857 * 4 :]
    compressed = zlib.compress(pixels)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"]
    objects.append(
        b"<< /Type /XObject /Subtype /Image /Width 857 /Height 581 /ColorSpace /DeviceCMYK "
        b"/BitsPerComponent 8 /Filter /FlateDecode /Length "
        + str(len(compressed)).encode()
        + b" >>\nstream\n"
        + compressed
        + b"\nendstream"
    )
    kids = []

    def text(x, y, value, size=10):
        value = value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        return f"BT /F1 {size} Tf {x} {y} Td ({value}) Tj ET"

    for index in range(summary_page):
        page_id = len(objects) + 1
        kids.append(page_id)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> "
            f"/XObject << /Im1 4 0 R >> >> /Contents {page_id + 1} 0 R >>".encode()
        )
        if index == 0:
            commands = [
                text(30, 760 - n * 16, value)
                for n, value in enumerate(
                    (
                        "www.citicards.com",
                        "Account number ending in: 1234",
                        "Billing Period: 01/01/26-01/31/26",
                        "Previous balance $100.00",
                        "New balance $90.00",
                        "Date Description Amount",
                        "01/10 PAYMENT -$20.00",
                        "01/15 GROCERY $10.00",
                    )
                )
            ]
            transform = matrix or "205.68 0 0 139.44 391.92 252"
            commands.append(f"q {transform} cm /Im1 Do Q")
            if duplicate_art:
                commands.append(f"q {transform} cm /Im1 Do Q")
            if cover_caption:
                commands.append("1 1 1 rg 400 310 190 40 re f")
            commands.append(text(amount_x, 292.8, "$12.00", font_size))
            if extra_money:
                commands.append(text(extra_money_x, 292.8, "$9.00"))
        elif index == summary_page - 1:
            commands = [
                text(425, 620, "From This Billing Period:")
                if period_header
                else text(30, 620, "Unrelated public heading"),
                text(425, 385, "CITI SIMPLICITY LIFETIME SAVINGS:", 8),
                text(483, 371, total),
                text(438, 600, "Interest: $2.00"),
                text(438, 580, "No Late Fee: $3.00"),
            ]
        else:
            commands = [text(30, 760, "Public continuation page")]
        content = "\n".join(commands).encode()
        objects.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{i} 0 R' for i in kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{n} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    out.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets))
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(out)


def synthetic_payload(source, *, expected_page=2):
    """Private recognizer seam only; production decode has no template parameter."""
    with pdfplumber.open(BytesIO(source)) as pdf:
        digest = worker._image_fingerprint(pdf.pages[0].images[0]["stream"])
        return worker._recognize(hashlib.sha256(source).hexdigest(), pdf, _templates={digest: expected_page})


def test_strict_json_parent_protocol_accepts_arrays_without_weak_coercion():
    payload = json.loads(json.dumps(valid_payload()))
    result = CitiBenefitEvidence.from_payload(payload, "a" * 64)
    assert len(result.amounts) == 2 and result.amounts[0].region.region == (445.0, 489.0, 481.0, 501.0)
    assert all(len(item.supporting_locations) == 3 for item in result.amounts)


@pytest.mark.parametrize(
    "case", ["source", "csv", "image_page", "art", "span", "region_page", "duplicate", "footer", "extra"]
)
def test_parent_protocol_rejects_malformed_or_inconsistent_support(case):
    payload = valid_payload()
    item = payload["amounts"][0]
    if case == "source":
        payload["source_sha256"] = "d" * 64
    if case == "csv":
        item["supporting_locations"][1] = {"kind": "csv_row", "row": 1}
    if case == "image_page":
        item["supporting_locations"][0]["page"] = 2
    if case == "art":
        item["supporting_locations"][0]["sha256"] = "e" * 64
    if case == "span":
        item["location"]["end_line"] = 21
    if case == "region_page":
        item["region"]["page"] = 2
    if case == "duplicate":
        item["supporting_locations"][1] = item["supporting_locations"][2]
    if case == "footer":
        payload["amounts"][1]["raw"] = "$13.00"
    if case == "extra":
        item["untrusted"] = True
    with pytest.raises(ValueError):
        CitiBenefitEvidence.from_payload(payload, "a" * 64)


def test_real_public_worker_returns_no_authority_for_unknown_art_and_redacts_invalid_source():
    source = benefit_pdf()
    assert bounded.decode_citi_benefits(source).amounts == ()
    with pytest.raises(WorkerError):
        bounded.decode_citi_benefits(source[:100])
    with pytest.raises(WorkerError, match="cancelled"):
        bounded.decode_citi_benefits(source, cancelled=lambda: True)


def test_known_test_art_geometry_labelled_cross_page_proof_keeps_scopes_separate():
    payload = synthetic_payload(benefit_pdf())
    assert Counter(a["role"] for a in payload["amounts"]) == {
        "citi_benefit_spotlight": 1,
        "citi_benefit_lifetime_total": 1,
        "citi_benefit_interest": 1,
        "citi_benefit_waived_fee": 1,
    }
    assert {a["raw"] for a in payload["amounts"]} == {"$12.00", "$2.00", "$3.00"}
    assert synthetic_payload(benefit_pdf(summary_page=3), expected_page=3)["amounts"]
    assert not synthetic_payload(benefit_pdf(summary_page=3), expected_page=2)["amounts"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"total": "$13.00"},
        {"extra_money": True},
        {"matrix": "-205.68 0 0 139.44 597.6 252"},
        {"amount_x": 510},
        {"font_size": 20},
        {"extra_money": True, "extra_money_x": 365},
        {"cover_caption": True},
        {"duplicate_art": True},
    ],
)
def test_mismatched_extra_or_rotated_amount_context_stays_unknown(kwargs):
    assert not synthetic_payload(benefit_pdf(**kwargs))["amounts"]


def test_unsupported_small_font_extra_money_is_still_in_exclusion_inventory():
    source = benefit_pdf(extra_money=True).replace(
        b"BT /F1 10 Tf 550 292.8 Td ($9.00)", b"BT /F1 06 Tf 592 292.8 Td ($9.00)"
    )
    assert not synthetic_payload(source)["amounts"]


def test_missing_period_header_retains_lifetime_proof_without_inventing_component_scope():
    payload = synthetic_payload(benefit_pdf(period_header=False))
    assert {item["role"] for item in payload["amounts"]} == {"citi_benefit_spotlight", "citi_benefit_lifetime_total"}


def test_parent_rejects_malformed_worker_json_source_drift_and_cancellation(monkeypatch):
    source = b"public source"
    for content in (b"{", json.dumps(valid_payload()).encode()):
        monkeypatch.setattr(bounded, "run_worker", lambda *_args, _out=content, **_kwargs: _out)
        with pytest.raises(WorkerError, match="invalid_citi_benefit_output"):
            bounded.decode_citi_benefits(source)
    content = json.dumps(valid_payload(hashlib.sha256(source).hexdigest())).encode()
    monkeypatch.setattr(bounded, "run_worker", lambda *_args, **_kwargs: content)
    with pytest.raises(WorkerError, match="cancelled"):
        bounded.decode_citi_benefits(source, cancelled=lambda: True)


def test_image_descriptor_pixel_and_rendering_boundaries():
    source = benefit_pdf()
    with pdfplumber.open(BytesIO(source)) as pdf:
        stream = pdf.pages[0].images[0]["stream"]
        assert worker._image_fingerprint(stream)
        for key, value in (
            ("Decode", [1, 0] * 4),
            ("DecodeParms", {}),
            ("SMask", True),
            ("Mask", True),
            ("ImageMask", False),
            ("Interpolate", True),
            ("ColorSpace", LIT("DeviceRGB")),
            ("Width", 856),
        ):
            saved = stream.attrs.copy()
            stream.attrs[key] = value
            assert worker._image_fingerprint(stream) is None
            stream.attrs.clear()
            stream.attrs.update(saved)
