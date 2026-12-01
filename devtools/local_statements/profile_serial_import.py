"""Profile serial import phases using only generated public synthetic PDFs."""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import os
import platform
import sys
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Lock
from time import perf_counter
from unittest.mock import patch

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPOSITORY / "client/src"), str(REPOSITORY / "client"), str(REPOSITORY)]


def workspace(root):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from parsetrail.core.data_catalog import key_id_for_public_key
    from parsetrail.core.preferences import Preferences, PreferencesPaths, save_preferences
    from parsetrail.core.profile_store import FinancialAccount, ProfileStore
    from parsetrail.core.workspace import Workspace
    from scripts.catalog_release import signed_catalog_bytes

    root.mkdir()
    declarations = root / "definitions"
    declarations.mkdir()
    pilot = REPOSITORY / "devtools/parser_engine_pilot"
    contexts = json.loads((pilot / "account-contexts.json").read_bytes())
    chosen = {}
    for name in ("capital-one-loan-pilot-definition.json", "occu-bank-pilot-definition.json"):
        content = (pilot / name).read_bytes()
        (declarations / name).write_bytes(content)
        parser_id = json.loads(content)["parser_id"]
        chosen[parser_id] = contexts[parser_id]
    (declarations / "account-contexts.json").write_text(json.dumps(chosen), encoding="utf-8")
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    catalog, signature, _ = signed_catalog_bytes(declarations, private, release_sequence=1, source_revision="0" * 40)
    del private
    result = Workspace.create(
        root / "review.db",
        root / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=PreferencesPaths(
            profile=root / "preferences.json",
            application=(root / "preferences.json").with_name("app-settings.json"),
            local=(root / "preferences.json").with_name("machine-settings.json"),
        ),
    )
    release = root / "release"
    release.mkdir()
    (release / "catalog.json").write_bytes(catalog)
    (release / "catalog.sig").write_bytes(signature)
    result.install_catalog_release(release)
    save_preferences(
        result.preferences_paths,
        Preferences(
            allow_abbreviated_account_matching=True,
            allow_assumed_posting_dates=True,
            import_preview_mode="when_needed",
            auto_post_loan_payments=True,
            auto_record_statement_values=False,
        ),
    )
    with ProfileStore.open(result.profile_path) as store:
        for account in (
            FinancialAccount(
                "loan",
                "Public loan",
                "liability",
                "capital_one",
                tracking_scope="principal_component",
                product_type="loan",
            ),
            FinancialAccount("cash", "Public checking", "asset", "occu", product_type="checking"),
            FinancialAccount("savings", "Public savings", "asset", "occu", product_type="savings"),
        ):
            store.add_financial_account(account)
    return result


def loan_document(index):
    from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page
    from devtools.parser_engine_pilot.test_loan_history_lines import lines

    year, month = 2000 + index // 12, index % 12 + 1
    principal, interest = 20000 + index, 2000

    def amount(value):
        return f"${value // 100:,}.{value % 100:02d}"

    source = lines(
        changes={
            2: f"Transactions between {month:02d}/01/{year} - {month:02d}/{calendar.monthrange(year, month)[1]:02d}/{year}",
            4: f"{month:02d}/15/{year} Payment Received -{amount(principal)} -{amount(interest)} = -{amount(principal + interest)}",
        }
    )
    return pdf_document((text_page("Capital One Auto Finance", *(line.raw for line in source.lines)),))


@contextmanager
def phases():
    """Inclusive timings: nested phases deliberately overlap, not additive CPU."""
    from parsetrail.core import (
        bounded_pdf_text,
        import_accounts,
        loan_automation,
        prepared_import,
        profile_imports,
        profile_store,
    )

    totals, calls = defaultdict(float), defaultdict(int)
    lock = Lock()

    def timed(label, original):
        def measured(*args, **kwargs):
            start = perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                with lock:
                    totals[label] += perf_counter() - start
                    calls[label] += 1

        return measured

    with ExitStack() as stack:
        for module, name, label in (
            (bounded_pdf_text, "run_worker", "decode"),
            (prepared_import.PreparedImportSession, "__init__", "preparation"),
            (profile_store, "_check_format", "format_validation"),
            (import_accounts, "_basis", "account_basis"),
            (import_accounts, "build_import_account_review", "account_review"),
            (prepared_import, "build_import_account_review", "account_review"),
            (profile_imports, "commit_import_accounts", "commit"),
            (loan_automation, "post_imported_loan_payment", "loan_automation"),
            (profile_store.ProfileStore, "_loan_component_rows", "loan_components"),
            (profile_store.ProfileStore, "_source_overlap_index", "overlap_index"),
        ):
            stack.enter_context(patch.object(module, name, timed(label, getattr(module, name))))
        original = profile_store.ProfileStore.open.__func__
        stack.enter_context(
            patch.object(profile_store.ProfileStore, "open", classmethod(timed("profile_open", original)))
        )
        yield totals, calls


def parity(profile_path):
    from parsetrail.core.financial_bindings import source_bindings
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.source_facts import TABLES
    from parsetrail.core.storage_journals import read_source_uses
    from parsetrail.core.transactions import transaction_scope

    with ProfileStore.open(profile_path, read_only=True) as store, transaction_scope(store):
        extractions = store.connection.execute(
            "SELECT lower(hex(s.sha256)),lower(hex(x.canonical_sha256)),x.canonical_version,"
            "lower(hex(d.sha256)),x.parser_id,x.definition_revision,x.engine_version,x.extractor_version "
            "FROM SourceExtractions x JOIN Sources s ON s.id=x.source_id JOIN Definitions d ON d.id=x.definition_id "
            "ORDER BY s.sha256,x.canonical_sha256"
        ).fetchall()
        values = {
            "extractions": extractions,
            "source_bindings": source_bindings(store.connection),
            "journals": store.connection.execute("SELECT key,payload FROM JournalEntries ORDER BY key").fetchall(),
            "allocations": sorted(read_source_uses(store.connection, "JournalAllocations")),
            "loan_events": store.connection.execute(
                "SELECT key,manifest,entry_versions,reference,reason FROM LoanEvents ORDER BY key"
            ).fetchall(),
            "loan_source_uses": sorted(read_source_uses(store.connection, "LoanSourceUses")),
            "consumed": sorted(store._active_consumed().items()),
        }
        source_fact_rows = {
            table: store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in TABLES
        }
        original_count, original_bytes = store.connection.execute(
            "SELECT count(*),coalesce(sum(length(content)),0) FROM SourceOriginals"
        ).fetchone()
        store._validate_common_journal_read()
    return {
        "sha256": hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest(),
        "sources": original_count,
        "original_bytes": original_bytes,
        "extractions": len(extractions),
        "source_fact_rows": source_fact_rows,
        "journals": len(values["journals"]),
        "loan_events": len(values["loan_events"]),
        "evidence_versions": sorted({(row[6], row[7]) for row in extractions}),
        "canonical_versions": sorted({row[2] for row in extractions}),
    }


def main(argv=None):
    from parsetrail.core.import_accounts import ImportAccountChoice, prepare_import_accounts

    from devtools.local_statements.benchmark_imports import source_document

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--files", type=int, default=24)
    parser.add_argument("--rows", type=int, default=24)
    parser.add_argument("--padding-kib", type=int, default=128)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args(argv)
    root = args.output.resolve()
    if root.exists() or not root.is_relative_to((REPOSITORY / "scratch").resolve()):
        parser.error("--output must be a new directory beneath repository scratch")
    if (
        not 6 <= args.files <= 200
        or not 1 <= args.rows <= 100
        or not 0 <= args.padding_kib <= 1024
        or not 1 <= args.workers <= 8
    ):
        parser.error("bounded public benchmark limits exceeded")
    root.mkdir(parents=True)
    for key, child in (("APPDATA", "appdata"), ("LOCALAPPDATA", "localappdata")):
        target = root / child
        target.mkdir()
        os.environ[key] = str(target)
    os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"
    paths = []
    for index in range(args.files):
        content = loan_document(index // 2) if index % 2 == 0 else source_document(index, args.rows)
        if len(content) < args.padding_kib * 1024:
            content += b"\n% public synthetic padding\n" * ((args.padding_kib * 1024 - len(content)) // 28 + 1)
        path = root / f"public-{index:04d}.pdf"
        path.write_bytes(content)
        paths.append(path)
    current = workspace(root / "workspace")
    reviews = 0

    def review(_path, proposal):
        nonlocal reviews
        reviews += 1
        parser_id = proposal.recognition.candidates[0].parser_id
        return prepare_import_accounts(
            proposal,
            tuple(
                ImportAccountChoice(
                    group.group_id,
                    "loan"
                    if parser_id == "pdf_capitaloneauto_202402"
                    else "savings"
                    if group.source_identity == "1234"
                    else "cash",
                )
                for group in proposal.groups
            ),
            parser_id,
        )

    progress = []
    source_bytes = sum(path.stat().st_size for path in paths)
    last = perf_counter()
    with phases() as (totals, calls):

        def completed(index, outcome):
            nonlocal last
            now = perf_counter()
            progress.append(
                {
                    "index": index,
                    "status": outcome.status,
                    "error": outcome.error_code,
                    "seconds": now - last,
                    "phase_seconds": dict(totals),
                    "phase_calls": dict(calls),
                }
            )
            last = now

        started = perf_counter()
        result = current.import_files(
            tuple(paths), review_import=review, preparation_workers=args.workers, progress=completed
        )
        elapsed = perf_counter() - started
    report = {
        "scope": "generated_public_only",
        "platform": platform.platform(),
        "files": args.files,
        "rows_per_cash_source": args.rows,
        "padding_kib": args.padding_kib,
        "workers": args.workers,
        "wall_seconds": elapsed,
        "phase_timings": "inclusive_nested_not_additive",
        "phase_seconds": dict(totals),
        "phase_calls": dict(calls),
        "progress": progress,
        "review_requests": reviews,
        "source_bytes": source_bytes,
        "parity": parity(current.profile_path),
        "failures": sum(item.status != "imported" for item in result.files),
    }
    (root / "profile.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "progress"}, sort_keys=True))
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
