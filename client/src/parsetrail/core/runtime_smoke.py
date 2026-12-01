"""Small synthetic operations that exercise packaged native dependencies."""

from __future__ import annotations

import base64
import hashlib
import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory


def check_build_provenance() -> None:
    """Require the frozen app to read its own matching release identity."""
    from parsetrail.core.build_metadata import read_build_metadata
    from parsetrail.core.client_targets import native_installer_target
    from parsetrail.version import __version__

    metadata = read_build_metadata()
    if metadata is None:
        raise RuntimeError("Frozen build metadata is missing or invalid")
    if metadata.client_version != __version__ or metadata.target_platform != native_installer_target():
        raise RuntimeError("Frozen build metadata does not match the running client version/target")


def _sample_pdf() -> bytes:
    stream = b"BT /F1 12 Tf 20 40 Td (ParseTrail smoke) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    document = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(document))
        document.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        document.extend(f"{offset:010d} 00000 n \n".encode())
    document.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(document)


def check_native_operations() -> None:
    """Use synthetic fixtures; never read settings, credentials, or financial data."""
    import sqlite3

    import numpy as np
    import openpyxl
    import pdfplumber
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from PySide6.QtGui import QImage
    from scipy.linalg import solve
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.naive_bayes import MultinomialNB

    from parsetrail.core.catalog_admission import admit_pilot_definition
    from parsetrail.core.data_catalog import CatalogCache, key_id_for_public_key
    from parsetrail.core.description_clustering import DescriptionClusterInput, cluster_descriptions
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.source_import import import_catalog_source
    from parsetrail.core.source_pipeline import build_source_evidence

    key = Ed25519PrivateKey.generate()
    message = b"ParseTrail frozen runtime smoke"
    key.public_key().verify(key.sign(message), message)
    connection = sqlite3.connect(":memory:")
    try:
        if connection.execute("SELECT ? + ?", (2, 3)).fetchone() != (5,):
            raise RuntimeError("SQLite smoke failed")
    finally:
        connection.close()
    workbook = openpyxl.Workbook()
    workbook.active.append(["ParseTrail smoke", 5])
    spreadsheet = BytesIO()
    workbook.save(spreadsheet)
    workbook.close()
    spreadsheet.seek(0)
    loaded = openpyxl.load_workbook(spreadsheet, read_only=True)
    try:
        if loaded.active["B1"].value != 5:
            raise RuntimeError("XLSX smoke failed")
    finally:
        loaded.close()
    with pdfplumber.open(BytesIO(_sample_pdf())) as pdf:
        if pdf.pages[0].extract_text() != "ParseTrail smoke":
            raise RuntimeError("PDF text smoke failed")
        # Rendering exercises the bundled PDFium and Pillow native libraries too.
        pdf.pages[0].to_image(resolution=36).original.close()
    definition = json.dumps(
        {
            "schema_version": 1,
            "parser_id": "synthetic_posted_cash_csv",
            "revision": "1",
            "suffix": ".csv",
            "kind": "activity_export",
            "capabilities": ["table_rows_v1"],
            "header": ["Date", "Account", "Description", "Amount", "ReportedBalance"],
            "columns": {
                "account": "Account",
                "date": "Date",
                "description": "Description",
                "total": "Amount",
                "balance": "ReportedBalance",
            },
            "date_format": "MM/DD/YYYY",
            "date_role": "posting_date",
            "money_format": "usd_symbol_2dp",
            "unknown_balance_literals": ["Unavailable"],
        }
    ).encode("utf-8")
    csv_source = b"Date,Account,Description,Amount,ReportedBalance\n10/01/2026,Checking A,Payment,$1.00,Unavailable\n"
    evidence = build_source_evidence(csv_source, definition, suffix=".csv")
    if evidence.parser_id != "synthetic_posted_cash_csv" or len(evidence.payload.rows) != 1:
        raise RuntimeError("ParseTrail parser smoke failed")
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    key_id = key_id_for_public_key(public)
    snapshot = json.dumps(
        {
            "schema_version": 1,
            "engine_contract": 1,
            "release_sequence": 1,
            "source_revision": "a" * 40,
            "key_id": key_id,
            "definitions": [
                {
                    "parser_id": "synthetic_posted_cash_csv",
                    "revision": "1",
                    "suffix": ".csv",
                    "size": len(definition),
                    "sha256": hashlib.sha256(definition).hexdigest(),
                    "content_base64": base64.b64encode(definition).decode("ascii"),
                }
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    with TemporaryDirectory(prefix="parsetrail-v2-smoke-") as temporary:
        root = Path(temporary)
        cache = CatalogCache(root / "catalog", {key_id: public}, admit_pilot_definition)
        cache.activate(snapshot, key.sign(snapshot))
        reopened = cache.load_current()
        if reopened is None:
            raise RuntimeError("ParseTrail catalog smoke failed")
        profile_path = root / "profile.db"
        with ProfileStore.create(profile_path) as profile:
            imported = import_catalog_source(profile, csv_source, catalog=reopened, suffix=".csv")
            if imported.evidence != evidence:
                raise RuntimeError("ParseTrail import smoke failed")
        with ProfileStore.open(profile_path, read_only=True) as profile:
            if profile.load_import(imported.source_sha256).evidence != evidence:
                raise RuntimeError("ParseTrail profile reopen smoke failed")
    if not np.allclose(solve(np.eye(2), np.array([2.0, 3.0])), [2.0, 3.0]):
        raise RuntimeError("Scientific-library smoke failed")
    vectorizer = TfidfVectorizer()
    features = vectorizer.fit_transform(["grocery apples", "grocery bread", "train ticket", "bus ticket"])
    model = MultinomialNB().fit(features, [0, 0, 1, 1])
    if model.predict(vectorizer.transform(["grocery apples"])).tolist() != [0]:
        raise RuntimeError("Categorization-library smoke failed")
    clusters = cluster_descriptions(
        tuple(
            DescriptionClusterInput(str(index), f"Juniper Cafe REF:{reference}", "outlays", frozenset({"expense"}))
            for index, reference in enumerate(("834729105", "274916830"))
        )
    )
    if (
        clusters.fallback_reason is not None
        or len(clusters.groups) != 1
        or set(clusters.groups[0].member_ids) != {"0", "1"}
        or clusters.groups[0].method != "similar"
    ):
        raise RuntimeError("Offline description-clustering smoke failed")
    if QImage(2, 2, QImage.Format.Format_RGB32).isNull():
        raise RuntimeError("Qt image smoke failed")
