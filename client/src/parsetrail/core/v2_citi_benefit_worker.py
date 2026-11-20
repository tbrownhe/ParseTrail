"""Fixed bounded older-Citi artwork and word-geometry extraction worker.

The two admitted images are static public caption artwork, without statement
values. Their captions explicitly identify lifetime savings and summary page.
Unknown artwork or unsupported rendering leaves the amount without this proof.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from io import BytesIO

from parsetrail.core.v2_citi_benefits import EXTRACTOR_VERSION, FINGERPRINT_VERSION, MONEY, STATIC_CAPTION_TEMPLATES
from parsetrail.core.v2_money_operations import usd_symbol_minor_v1
from parsetrail.core.v2_worker_limits import enforce_child_memory_limit

MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_OUTPUT_BYTES = 256 * 1024
MAX_IMAGE_ENCODED_BYTES = 512 * 1024
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_CHARS = 100_000


def _name(value):
    return getattr(value, "name", None)


def _image_fingerprint(stream):
    """Bind every supported rendering attribute and exact decoded CMYK pixels."""
    from pdfminer.pdftypes import resolve1

    attrs = stream.attrs
    if set(attrs) - {
        "Type",
        "Subtype",
        "Name",
        "Width",
        "Height",
        "BitsPerComponent",
        "ColorSpace",
        "Filter",
        "Length",
    }:
        return None
    filters = resolve1(attrs.get("Filter"))
    if not isinstance(filters, list):
        filters = [filters]
    if (
        attrs.get("Width") != 857
        or attrs.get("Height") != 581
        or attrs.get("BitsPerComponent") != 8
        or _name(resolve1(attrs.get("ColorSpace"))) != "DeviceCMYK"
        or [_name(value) for value in filters] != ["FlateDecode"]
        or _name(attrs.get("Subtype")) != "Image"
    ):
        return None
    encoded = stream.get_rawdata()
    # pdfminer caches decoded pixels and releases rawdata. Repeated uses of
    # the same XObject must still be recognized, including duplicate-art refusal.
    if encoded is not None and len(encoded) > MAX_IMAGE_ENCODED_BYTES:
        return None
    if encoded is None and getattr(stream, "data", None) is None:
        return None
    pixels = stream.get_data()
    if len(pixels) != 857 * 581 * 4 or len(pixels) > MAX_IMAGE_BYTES:
        return None
    descriptor = {
        "version": FINGERPRINT_VERSION,
        "width": 857,
        "height": 581,
        "bits": 8,
        "color_space": "DeviceCMYK",
        "filter": ["FlateDecode"],
        "decode": None,
        "decode_parms": None,
        "image_mask": False,
        "interpolate": False,
        "mask": False,
        "soft_mask": False,
    }
    prefix = json.dumps(descriptor, sort_keys=True, separators=(",", ":")).encode() + b"\0"
    return hashlib.sha256(prefix + pixels).hexdigest()


def _matrices(layout):
    from pdfminer.layout import LTFigure, LTImage

    result = {}

    def visit(node, matrix=None):
        if isinstance(node, LTFigure):
            matrix = node.matrix
        if isinstance(node, LTImage):
            result.setdefault(id(node.stream), []).append(matrix)
        if hasattr(node, "__iter__"):
            for child in node:
                visit(child, matrix)

    visit(layout)
    return result


def _upright(matrix):
    return (
        matrix is not None
        and len(matrix) == 6
        and all(type(value) in (int, float) and math.isfinite(value) for value in matrix)
        and matrix[0] > 0
        and matrix[3] > 0
        and abs(matrix[1]) < 0.000001
        and abs(matrix[2]) < 0.000001
    )


def _box_region(box):
    return [float(value) for value in box]


def _region(page, box):
    return {"kind": "pdf_region", "page": page, "region": _box_region(box)}


def _inside(point, box):
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def _amount_inside(item, box):
    # Some admitted embedded Citi fonts report a 58pt nominal font box while
    # their visible digits occupy the 10pt field. Preserve that actual raw box,
    # require every glyph baseline plus full horizontal extent in the field,
    # and reject font/matrix growth outside the two observed finite profiles.
    return (
        item["supported"]
        and box[0] <= item["region"][0] < item["region"][2] <= box[2]
        and box[1] <= item["baseline_min"] <= item["baseline_max"] <= box[3]
    )


def _amount_overlaps(item, box):
    if not item["supported"]:
        return _overlaps(item["region"], box)
    return (
        item["region"][0] < box[2]
        and item["region"][2] > box[0]
        and (box[1] <= item["baseline_min"] <= box[3] or box[1] <= item["baseline_max"] <= box[3])
    )


def _overlaps(left, right):
    return left[0] < right[2] and left[2] > right[0] and left[1] < right[3] and left[3] > right[1]


def _glyph_match(page, textmap, start, end):
    chars = [char for _text, char in textmap.tuples[start:end] if char is not None]
    if not chars or any(not _upright(char.get("matrix")) for char in chars):
        return None
    if any(
        not (8 <= char.get("size", 0) <= 14 or 57.5 <= char.get("size", 0) <= 58.5)
        or abs(char["matrix"][0] - 1) > 0.000001
        or abs(char["matrix"][3] - 1) > 0.000001
        for char in chars
    ):
        return None
    baselines = [page.height - char["matrix"][5] for char in chars]
    if max(baselines) - min(baselines) > 2:
        return None
    box = (
        min(char["x0"] for char in chars),
        min(char["top"] for char in chars),
        max(char["x1"] for char in chars),
        max(char["bottom"] for char in chars),
    )
    if not all(math.isfinite(value) for value in box) or not (0 <= box[0] < box[2] <= page.width):
        return None
    baseline = sum(baselines) / len(baselines)
    line = textmap.as_string[:start].count("\n") + 1
    return {
        "region": box,
        "anchor": ((box[0] + box[2]) / 2, baseline),
        "baseline_min": min(baselines),
        "baseline_max": max(baselines),
        "line": line,
        "line_sha256": hashlib.sha256(textmap.as_string.splitlines()[line - 1].encode()).hexdigest(),
    }


def _page_data(page):
    if page.rotation or abs(page.width - 612) > 0.1 or abs(page.height - 792) > 0.1 or len(page.chars) > MAX_CHARS:
        return None
    textmap = page.get_textmap(layout=True)
    if "".join(text for text, _char in textmap.tuples) != textmap.as_string:
        return None
    money = []
    covered = set()
    for match in re.finditer(MONEY, textmap.as_string):
        glyphs = _glyph_match(page, textmap, match.start(), match.end())
        if glyphs is not None:
            money.append(dict(glyphs, raw=match.group(), supported=True))
            covered.update(range(match.start(), match.end()))
        else:
            chars = [char for _text, char in textmap.tuples[match.start() : match.end()] if char is not None]
            if chars:
                money.append(
                    {
                        "region": (
                            min(c["x0"] for c in chars),
                            min(c["top"] for c in chars),
                            max(c["x1"] for c in chars),
                            max(c["bottom"] for c in chars),
                        ),
                        "supported": False,
                    }
                )
                covered.update(range(match.start(), match.end()))
    # Unsupported fonts, rotations and malformed dollar tokens cannot disappear
    # from the exclusion inventory merely because they cannot receive a role.
    for index, (text, char) in enumerate(textmap.tuples):
        if text != "$" or char is None or index in covered:
            continue
        box = tuple(char[key] for key in ("x0", "top", "x1", "bottom"))
        if not all(math.isfinite(value) for value in box):
            return None
        money.append({"region": box, "supported": False})
    return textmap, money


def _recognize(source_sha256, pdf, *, _templates=None):
    """Private pure-test seam; the public worker always uses built-in templates."""
    templates = STATIC_CAPTION_TEMPLATES if _templates is None else _templates
    empty = {"source_sha256": source_sha256, "extractor_version": EXTRACTOR_VERSION, "amounts": []}
    if not 1 <= len(pdf.pages) <= 100:
        raise ValueError("page_limit")
    first = pdf.pages[0]
    first_data = _page_data(first)
    if first_data is None or len(first.images) > 1000:
        return empty
    matrices = _matrices(first.layout)
    matches = []
    for ordinal, image in enumerate(first.images, 1):
        if image["srcsize"] != (857, 581):
            continue
        fingerprint = _image_fingerprint(image["stream"])
        if fingerprint not in templates:
            continue
        image_matrices = matrices.get(id(image["stream"]), ())
        if len(image_matrices) != 1 or not _upright(image_matrices[0]):
            return empty
        box = tuple(image[key] for key in ("x0", "top", "x1", "bottom"))
        width, height = box[2] - box[0], box[3] - box[1]
        if not (390 <= box[0] <= 394 and 399 <= box[1] <= 409 and 205 <= width <= 206.5 and 139 <= height <= 140.5):
            return empty
        matches.append((ordinal, fingerprint, box, templates[fingerprint]))
    if len(matches) != 1:
        return empty
    ordinal, fingerprint, box, summary_page = matches[0]
    if summary_page not in (2, 3) or len(pdf.pages) < summary_page:
        return empty
    width, height = box[2] - box[0], box[3] - box[1]
    protected = (
        (
            box[0] + 32 / 857 * width,
            box[1] + 90 / 581 * height,
            box[0] + 470 / 857 * width,
            box[1] + 285 / 581 * height,
        ),
        (
            box[0] + 32 / 857 * width,
            box[1] + 285 / 581 * height,
            box[0] + 825 / 857 * width,
            box[1] + 340 / 581 * height,
        ),
    )
    for other_ordinal, image in enumerate(first.images, 1):
        if other_ordinal != ordinal and any(
            _overlaps(tuple(image[key] for key in ("x0", "top", "x1", "bottom")), region) for region in protected
        ):
            return empty
    for graphic in first.rects + first.curves:
        if graphic.get("fill") and any(
            _overlaps(tuple(graphic[key] for key in ("x0", "top", "x1", "bottom")), region) for region in protected
        ):
            return empty
    # The static artwork's white amount field. All dynamic dollars in this art
    # must belong to that one field; extra amounts are not silently covered.
    field = (
        box[0] + 35 / 857 * (box[2] - box[0]),
        box[1] + 345 / 581 * (box[3] - box[1]),
        box[0] + 580 / 857 * (box[2] - box[0]),
        box[1] + 440 / 581 * (box[3] - box[1]),
    )
    in_art = [item for item in first_data[1] if _amount_overlaps(item, box)]
    if len(in_art) != 1 or not _amount_inside(in_art[0], field):
        return empty
    spotlight = in_art[0]
    summary = pdf.pages[summary_page - 1]
    summary_data = _page_data(summary)
    if summary_data is None:
        return empty
    textmap, money = summary_data
    labels = []
    for match in re.finditer(r"CITI\s+SIMPLICITY\s+LIFETIME\s+SAVINGS:", textmap.as_string):
        glyphs = _glyph_match(summary, textmap, match.start(), match.end())
        if glyphs and glyphs["region"][0] >= 380 and 250 <= glyphs["anchor"][1] <= 650:
            labels.append(glyphs)
    if len(labels) != 1:
        return empty
    label = labels[0]
    totals = [
        item
        for item in money
        if item["supported"]
        and 4 <= item["anchor"][1] - label["anchor"][1] <= 30
        and label["region"][0] - 10 <= item["anchor"][0] <= label["region"][2] + 10
    ]
    if len(totals) != 1:
        return empty
    total = totals[0]
    try:
        if usd_symbol_minor_v1(total["raw"]) != usd_symbol_minor_v1(spotlight["raw"]):
            return empty
    except ValueError:
        return empty
    image_location = {
        "kind": "pdf_image",
        "page": 1,
        "ordinal": ordinal,
        "region": _box_region(box),
        "sha256": fingerprint,
        "fingerprint_version": FINGERPRINT_VERSION,
    }
    supports = [image_location, _region(summary_page, label["region"]), _region(summary_page, total["region"])]
    amounts = []

    def add(role, page_number, item, extra=()):
        amounts.append(
            {
                "role": role,
                "raw": item["raw"],
                "location": {"kind": "pdf_line", "page": page_number, "line": item["line"]},
                "line_sha256": item["line_sha256"],
                "region": _region(page_number, item["region"]),
                "supporting_locations": supports + list(extra),
            }
        )

    add("citi_benefit_spotlight", 1, spotlight)
    add("citi_benefit_lifetime_total", summary_page, total)
    # Labelled components are retained independently. A current billing-period
    # component sum does not establish the cumulative lifetime amount.
    period_headers = []
    for match in re.finditer(r"From\s+This\s+Billing\s+Period:", textmap.as_string, re.I):
        heading = _glyph_match(summary, textmap, match.start(), match.end())
        if heading and heading["region"][0] >= 400 and 100 <= heading["anchor"][1] < label["anchor"][1] - 20:
            period_headers.append(heading)
    if len(period_headers) != 1:
        return dict(empty, amounts=amounts)
    period_header = period_headers[0]
    for pattern, role in (
        (rf"Interest:\s*(?P<amount>{MONEY})", "citi_benefit_interest"),
        (rf"No Late Fee:\s*(?P<amount>{MONEY})", "citi_benefit_waived_fee"),
    ):
        candidates = []
        for match in re.finditer(pattern, textmap.as_string, re.I):
            printed_label = _glyph_match(summary, textmap, match.start(), match.start("amount"))
            item = _glyph_match(summary, textmap, match.start("amount"), match.end("amount"))
            if (
                printed_label
                and item
                and printed_label["region"][0] >= 400
                and (
                    period_header["anchor"][1] + 3 <= item["anchor"][1] < label["anchor"][1] - 10
                    and abs(item["anchor"][1] - printed_label["anchor"][1]) <= 2
                    and printed_label["region"][2] <= item["region"][0] <= printed_label["region"][2] + 120
                )
            ):
                candidates.append((dict(item, raw=match["amount"]), printed_label))
        if len(candidates) == 1:
            item, printed_label = candidates[0]
            add(
                role,
                summary_page,
                item,
                (_region(summary_page, period_header["region"]), _region(summary_page, printed_label["region"])),
            )
    return dict(empty, amounts=amounts)


def extract(source: bytes):
    import pdfplumber

    if type(source) is not bytes or not 0 < len(source) <= MAX_SOURCE_BYTES:
        raise ValueError("source_size")
    with pdfplumber.open(BytesIO(source)) as pdf:
        return _recognize(hashlib.sha256(source).hexdigest(), pdf)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    try:
        if len(args) != 1:
            raise ValueError("worker_arguments")
        enforce_child_memory_limit(args[0])
        output = json.dumps(extract(sys.stdin.buffer.read(MAX_SOURCE_BYTES + 1)), separators=(",", ":")).encode()
        if len(output) > MAX_OUTPUT_BYTES:
            raise ValueError("output_limit")
    except Exception:
        return 1
    sys.stdout.buffer.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
