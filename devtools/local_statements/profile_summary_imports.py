"""Profile source-backed summary automation against a public mixed archive.

Seeded value records are synthetic fixture history, not owner acceptance. Future
statements use the real value automation; the worker check uses signed local
public declarations and the ordinary workspace/PDF pipeline.
"""

# ruff: noqa: E402
import argparse
import calendar
import ctypes
import gc
import json
import os
import platform
import sqlite3
import sys
import time
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPOSITORY / "client/src"), str(REPOSITORY / "client"), str(REPOSITORY)]
from parsetrail.core.import_accounts import _profile_identity
from parsetrail.core.investment_summary_lines import parse_investment_summary
from parsetrail.core.occu_bank_lines import parse_occu_bank
from parsetrail.core.pdf_lines import page_lines
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileStore, _transfer_record_digest
from parsetrail.core.single_column_summary import parse_plan_label_summary, parse_single_column_summary
from parsetrail.core.source_facts import read_source_facts, read_source_sections
from parsetrail.core.source_values import make_source_value_proof, proof_payload
from parsetrail.core.statement_value_automation import record_imported_statement_value
from parsetrail.core.transactions import transaction_scope

from devtools.parser_engine_pilot import test_investment_summary_lines as hsa
from devtools.parser_engine_pilot import test_plan_label_summary as fid
from devtools.parser_engine_pilot import test_single_column_summary as van
from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page

bankdef = (REPOSITORY / "devtools/parser_engine_pilot/occu-bank-pilot-definition.json").read_bytes()


def sample(kind, index, *, padding_kib=64, brand=False):
    if kind == "van":
        year, month = 1990 + index // 4, (index % 4) * 3 + 1
        endmonth = month + 2
        start = f"{month:02d}/01/{year}"
        end = f"{endmonth:02d}/{calendar.monthrange(year, endmonth)[1]:02d}/{year}"
        lines = [r.raw for r in van.lines().lines]
        lines[0] = "ACCOUNT SUMMARY: " + start + " - " + end
        for n, value in {
            1: "",
            2: "EMPLOYEES 123456",
            3: "Beginning balance $100.00",
            4: "Your contributions $50.00",
            5: "",
            7: "Market gain/loss -$5.00",
            9: "Ending balance $170.00",
        }.items():
            lines[n] = value
        definition, parser = van.DEFINITION, parse_single_column_summary
    elif kind == "fid":
        year, month = 2000 + index // 12, index % 12 + 1
        last = calendar.monthrange(year, month)[1]
        lines = [
            r.raw.replace("01/01/2026", f"{month:02d}/01/{year}").replace(
                "01/31/2026", f"{month:02d}/{last:02d}/{year}"
            )
            for r in fid.lines().lines
        ]
        definition, parser = fid.DEFINITION, parse_plan_label_summary
    elif kind == "hsa":
        year, month = 2010 + index // 12, index % 12 + 1
        last = calendar.monthrange(year, month)[1]
        lines = [r.raw for r in hsa.lines().lines]
        lines[1] = f"{calendar.month_name[month]} 1, {year} - {calendar.month_name[month]} {last}, {year}"
        definition, parser = hsa.DEFINITION, parse_investment_summary
    else:
        lines = [
            "Oregon Community Credit Union MemberNumber",
            "FROM 01/01/26",
            "TO 01/31/26",
            "XXXXXX1234 - PRIMARY SAVINGS .",
            "Previous Balance.................... $100.00",
            "Ending Balance...................... $100.00",
            "XXXXXX5678 - REMARKABLE CHECKING .",
            "Previous Balance.................... $1,000.00",
            "Ending Balance...................... $760.00",
        ]
        for n in range(24):
            lines.append(f"01/{n + 1:02d} # Public source {index} row {n} ($10.00) ${990 - n * 10}.00")
        definition, parser = bankdef, parse_occu_bank
    lines = [line for line in lines if line.strip()]
    if brand:
        lines.insert(0, "Vanguard vanguard.com")
    raw = pdf_document((text_page(*lines),))
    raw += b"\n% public synthetic padding\n" * max(0, (padding_kib * 1024 - len(raw)) // 28)
    evidence = parser(
        definition, page_lines(raw, ["\n".join(lines)], extraction_library="pdfplumber-bounded-simple-v1")
    )
    return raw, definition, evidence


def seed(path, count, *, padding_kib=64):
    started = time.perf_counter()
    pending = []
    indices = defaultdict(int)
    with ProfileStore.create(path) as s:
        for a in (
            FinancialAccount("van", "Public Vanguard", "asset", "vanguard", product_type="investment"),
            FinancialAccount("fid", "Public Fidelity", "asset", "fidelity", product_type="investment"),
            FinancialAccount("hsa", "Public HSA", "asset", "fidelity", product_type="investment"),
            FinancialAccount("bank", "Public Checking", "asset", "occu", product_type="checking"),
            FinancialAccount("sav", "Public Savings", "asset", "occu", product_type="savings"),
        ):
            s.add_financial_account(a)
        with transaction_scope(s, write=True):
            account_ids = dict(s.connection.execute("SELECT key,id FROM Accounts"))
            for i in range(count):
                kind = ("van", "van", "fid", "fid", "hsa", "bank", "bank")[i % 7]
                j = indices[kind]
                indices[kind] += 1
                raw, d, e = sample(kind, j, padding_kib=padding_kib)
                s.import_source(raw, d, e, suffix=".pdf")
                for section in e.payload.accounts:
                    s.bind_source_account(
                        e.source_sha256,
                        section.source_identity,
                        section.source_identity_form,
                        kind if kind != "bank" or section.source_identity == "5678" else "sav",
                    )
                if kind != "bank":
                    pending.append((kind, e))
            created = "2026-11-23T00:00:00.000Z"
            for number, (account, e) in enumerate(pending, 1):
                facts = read_source_facts(s.connection, e.source_sha256)
                (section,) = read_source_sections(s.connection, e.source_sha256)
                p = make_source_value_proof(facts, section, financial_kind="asset", tracking_scope="account_total")
                rawproof = proof_payload(p)
                fields = (
                    number,
                    account,
                    p.value_date.iso,
                    p.amount_minor,
                    "account_total",
                    "Public synthetic seed",
                    "Public synthetic seed",
                    None,
                    _transfer_record_digest("synthetic-seed", e.source_sha256),
                )
                checksum = _transfer_record_digest(*fields, created, "source", rawproof, 0)
                s.connection.execute(
                    "INSERT INTO AccountDatedValues VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        fields[0],
                        account_ids[account],
                        *fields[2:],
                        bytes.fromhex(checksum),
                        created,
                        "source",
                        rawproof,
                        0,
                    ),
                )
    print("seed", count, len(pending), "seconds", round(time.perf_counter() - started, 3), flush=True)
    return dict(indices)


class PM(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [
        (x, ctypes.c_size_t)
        for x in (
            "PeakWorkingSetSize",
            "WorkingSetSize",
            "QuotaPeakPagedPoolUsage",
            "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage",
            "QuotaNonPagedPoolUsage",
            "PagefileUsage",
            "PeakPagefileUsage",
        )
    ]


def rss():
    if sys.platform != "win32":
        return None
    m = PM()
    m.cb = ctypes.sizeof(m)
    ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    fn = ctypes.windll.psapi.GetProcessMemoryInfo
    fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(PM), ctypes.c_ulong]
    fn.restype = ctypes.c_int
    if not fn(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(m), m.cb):
        raise ctypes.WinError()
    return m.WorkingSetSize


stats = defaultdict(float)
calls = defaultdict(int)


def wrap(name, original):
    def run(*a, **k):
        t = time.perf_counter()
        try:
            return original(*a, **k)
        finally:
            stats[name] += time.perf_counter() - t
            calls[name] += 1

    return run


preferences = Preferences(auto_record_statement_values=True)


def consume(path, index, *, store=None):
    raw, d, e = sample("van", index)
    t = time.perf_counter()
    stats.clear()
    calls.clear()
    with ExitStack() as stack:
        s = store if store is not None else stack.enter_context(ProfileStore.open(path))
        if s.source_imported(raw):
            return {"status": "already_imported", "seconds": time.perf_counter() - t, "rss": rss()}
        s.import_source(raw, d, e, suffix=".pdf")
        s.bind_source_account(
            e.source_sha256, e.payload.accounts[0].source_identity, e.payload.accounts[0].source_identity_form, "van"
        )
        imported = time.perf_counter()
        a = record_imported_statement_value(
            s, e.source_sha256, preferences=preferences, expected_profile=_profile_identity(s), authorize=lambda: None
        )
    return {
        "status": a.status,
        "seconds": time.perf_counter() - t,
        "automation_seconds": time.perf_counter() - imported,
        "phase_seconds": dict(stats),
        "calls": dict(calls),
        "rss": rss(),
        "gc_collections": [x["collections"] for x in gc.get_stats()],
    }


def worker_check(profile, directory, index):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from parsetrail.core.data_catalog import key_id_for_public_key
    from parsetrail.core.import_accounts import ImportAccountChoice, prepare_import_accounts
    from parsetrail.core.preferences import PreferencesPaths, save_preferences
    from parsetrail.core.workspace import Workspace
    from scripts.catalog_release import signed_catalog_bytes

    directory.mkdir()
    declarations = directory / "definitions"
    declarations.mkdir()
    name = "vanguard-summary-pilot-definition.json"
    (declarations / name).write_bytes(van.DEFINITION)
    contexts = json.loads((REPOSITORY / "devtools/parser_engine_pilot/account-contexts.json").read_bytes())
    (declarations / "account-contexts.json").write_text(
        json.dumps({"pdf_vanguard_202210": contexts["pdf_vanguard_202210"]})
    )
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    catalog, signature, _ = signed_catalog_bytes(declarations, private, release_sequence=1, source_revision="0" * 40)
    release = directory / "release"
    release.mkdir()
    (release / "catalog.json").write_bytes(catalog)
    (release / "catalog.sig").write_bytes(signature)
    workspace = Workspace(
        profile,
        directory / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=PreferencesPaths(
            profile=directory / "preferences.json",
            application=(directory / "preferences.json").with_name("app-settings.json"),
            local=(directory / "preferences.json").with_name("machine-settings.json"),
        ),
    )
    workspace.install_catalog_release(release)
    save_preferences(
        workspace.preferences_paths, Preferences(auto_post_loan_payments=False, auto_record_statement_values=True)
    )
    raw, _definition, _evidence = sample("van", index, brand=True)
    source = directory / "public-vanguard.pdf"
    source.write_bytes(raw)

    def choose(_path, review):
        return prepare_import_accounts(
            review, tuple(ImportAccountChoice(group.group_id, "van") for group in review.groups), "pdf_vanguard_202210"
        )

    started = time.perf_counter()
    result = workspace.import_files((source,), review_import=choose, preparation_workers=1)
    elapsed = time.perf_counter() - started
    assert result.files[0].status == "imported", result
    assert result.files[0].statement_value_automation.status == "recorded", result
    return {"seconds": elapsed, "status": "recorded", "bounded_pdf_worker": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--prefix", type=int, default=350)
    parser.add_argument("--futures", type=int, default=3)
    parser.add_argument("--padding-kib", type=int, default=64)
    parser.add_argument("--compare-gc", action="store_true", help="Diagnostic only; normal GC is otherwise preserved")
    args = parser.parse_args(argv)
    root = args.output.resolve()
    if root.exists() or not root.is_relative_to((REPOSITORY / "scratch").resolve()):
        parser.error("--output must name a new directory beneath repository scratch")
    if not 0 <= args.prefix <= 1000 or not 1 <= args.futures <= 8 or not 0 <= args.padding_kib <= 512:
        parser.error("public profiling limits exceeded")
    root.mkdir(parents=True)
    for key in ("APPDATA", "LOCALAPPDATA"):
        target = root / key.lower()
        target.mkdir()
        os.environ[key] = str(target)
    os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"
    report = {
        "scope": "generated_public_mixed_sources_with_synthetic_value_history",
        "prefix": args.prefix,
        "padding_kib": args.padding_kib,
        "platform": platform.platform(),
        "measurement": "inclusive timings; seeded prefix excludes decoding; continuous retains one admitted store; restart includes per-import admission; worker includes bounded PDF pipeline",
        "runs": [],
    }
    base = root / "prefix.db"
    indices = seed(base, args.prefix, padding_kib=args.padding_kib)
    first = indices.get("van", 0)
    with ExitStack() as stack:
        for name in (
            "_read_dated_values",
            "_read_dated_values_uncached",
            "_validate_dated_source_proof_evidence",
            "load_import",
            "_account_anchor_basis",
            "_source_value_candidates",
            "_validate_account_metadata",
        ):
            stack.enter_context(patch.object(ProfileStore, name, wrap(name, getattr(ProfileStore, name))))
        for mode in ("continuous", "restart", *(("collect",) if args.compare_gc else ())):
            target = root / f"{mode}.db"
            with sqlite3.connect(base) as src, sqlite3.connect(target) as dst:
                src.backup(dst)
            results, duplicates = [], []
            if mode == "restart":
                for offset in range(args.futures):
                    results.append(consume(target, first + offset))
            else:
                with ProfileStore.open(target) as store:
                    for _ in range(args.prefix):
                        store.source_ids()
                    for offset in range(args.futures):
                        if mode == "collect":
                            gc.collect()
                        results.append(consume(target, first + offset, store=store))
                    if mode == "continuous":
                        duplicates = [consume(target, first + offset, store=store) for offset in range(args.futures)]
            run = {"mode": mode, "results": results, "duplicates": duplicates}
            report["runs"].append(run)
            print(json.dumps(run), flush=True)
    worker_profile = root / "worker.db"
    with sqlite3.connect(base) as src, sqlite3.connect(worker_profile) as dst:
        src.backup(dst)
    report["worker"] = worker_check(worker_profile, root / "worker", first)
    (root / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(root / "results.json"), "worker": report["worker"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
