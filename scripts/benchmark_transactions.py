"""Fresh synthetic transaction benchmark; never accepts an existing profile.

Run with client/.venv/Scripts/python.exe scripts/benchmark_transactions.py
--smoke --repeats 2. Omit --smoke for 946 sources / 19,169 observations /
1,755 saved entries followed by a genuine 1,562-entry Review confirmation.
All databases live in a newly created temporary directory. --output writes only
aggregate JSON, never evidence, source identifiers or a reusable profile path.
--scale 2 doubles source/history size while retaining the same 1,562-entry new
confirmation. Baseline confirmations use batches of at most 2,000 selected rows.
--setup-pause-file lets
an integrator briefly pause its source loop by creating that control file.
"""

from __future__ import annotations

import argparse
import cProfile
import ctypes
import json
import math
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client/src"))

from parsetrail.core import extraction_storage, storage_journals  # noqa: E402
from parsetrail.core.evidence_reference import ExtractionNodeRef, encode_source_allocation  # noqa: E402
from parsetrail.core.extraction_canonical import extraction_fingerprint  # noqa: E402
from parsetrail.core.institutions import Institution  # noqa: E402
from parsetrail.core.ordinary_batch import OrdinaryCategorySelection, OrdinaryTransferSelection  # noqa: E402
from parsetrail.core.preferences import (  # noqa: E402
    Preferences,
    PreferencesPaths,
    save_preferences,
)
from parsetrail.core.profile_commands import StoreCommand, profile_operations  # noqa: E402
from parsetrail.core.profile_review import ProfileReviewGroup  # noqa: E402
from parsetrail.core.profile_service import ProfileOperation, ProfileService  # noqa: E402
from parsetrail.core.profile_store import FinancialAccount, ProfileStore  # noqa: E402
from parsetrail.core.source_evidence import SourceEvidence  # noqa: E402
from parsetrail.core.source_pipeline import build_source_evidence  # noqa: E402


@dataclass(frozen=True)
class Shape:
    sources: int = 946
    observations: int = 19169
    baseline_entries: int = 1755
    new_entries: int = 1562
    transfer_pairs: int = 200


MAX_BASELINE_BATCH_ROWS = 2000


def make_shape(*, scale=1, smoke=False):
    if scale not in (1, 2) or smoke and scale != 1:
        raise ValueError("synthetic_shape_scale_invalid")
    if smoke:
        return Shape(12, 240, 35, 32, 5)
    return Shape(**{key: value if key == "new_entries" else value * scale for key, value in asdict(Shape()).items()})


class Meter:
    """Execute/fetch elapsed includes SQLite row materialization, excludes callers."""

    def __init__(self):
        self.reset("setup")

    def reset(self, stage):
        self.stage = stage
        self.sql_count = 0
        self.sql_seconds = 0.0
        self.commit_seconds = 0.0
        self.sql = defaultdict(lambda: [0, 0.0])
        self.decodes = 0
        self.extraction_reconstructions = 0
        self.archive_reads = 0
        self.journal_payload_reads = 0
        self.journal_digest_reads = 0
        self.typed_journal_reads = 0
        self.journal_audits = 0
        self.handler_seconds = 0.0
        self.handler_cpu_seconds = 0.0
        self.first_write = None
        self.handler_started = None

    def record(self, sql, elapsed, *, execute=False, entry=None):
        if entry is None:
            entry = self.sql[" ".join(sql.split())[:230]]
        self.sql_seconds += elapsed
        entry[0] += int(execute)
        entry[1] += elapsed
        self.sql_count += int(execute)
        if sql.strip().upper() == "COMMIT":
            self.commit_seconds += elapsed
        if execute and self.first_write is None and sql.lstrip().upper().startswith(("INSERT ", "UPDATE ", "DELETE ")):
            self.first_write = time.perf_counter() - elapsed

    def result(self, wall, cpu):
        return {
            "stage": self.stage,
            "wall_seconds": wall,
            "cpu_seconds": cpu,
            "sql_count": self.sql_count,
            "sql_seconds": self.sql_seconds,
            "commit_seconds": self.commit_seconds,
            "handler_seconds": self.handler_seconds,
            "handler_cpu_seconds": self.handler_cpu_seconds,
            "preflight_seconds": (
                self.first_write - self.handler_started
                if self.first_write is not None and self.handler_started is not None
                else None
            ),
            # Includes service snapshot/token checks, immutable result copying,
            # queue delivery and the caller's immutable argument copy.
            "service_delivery_seconds": max(0.0, wall - self.handler_seconds - self.commit_seconds),
            "evidence_decodes": self.decodes,
            "extraction_reconstructions": self.extraction_reconstructions,
            "archive_read_authorizations": self.archive_reads,
            "journal_payload_read_authorizations": self.journal_payload_reads,
            "journal_digest_read_authorizations": self.journal_digest_reads,
            "typed_journal_read_authorizations": self.typed_journal_reads,
            "completed_journal_audits": self.journal_audits,
            "top_sql": [
                {"sql": sql, "calls": value[0], "seconds": value[1]}
                for sql, value in sorted(self.sql.items(), key=lambda item: item[1][1], reverse=True)[:8]
            ],
            "most_repeated_sql": [
                {"sql": sql, "calls": value[0], "seconds": value[1]}
                for sql, value in sorted(self.sql.items(), key=lambda item: item[1][0], reverse=True)[:12]
            ],
        }


METER = Meter()
PROFILE_STAGES = frozenset()
CPU_PROFILES = []
_MEMORY_API = None
SETUP_PAUSE_FILE = None
SETUP_PAUSE_SECONDS = 0.0


def setup_checkpoint(label):
    if SETUP_PAUSE_FILE is None or not SETUP_PAUSE_FILE.exists():
        return
    print(f"synthetic setup paused at {label}", file=sys.stderr, flush=True)
    started = time.perf_counter()
    while SETUP_PAUSE_FILE.exists():
        time.sleep(0.05)
    global SETUP_PAUSE_SECONDS
    SETUP_PAUSE_SECONDS += time.perf_counter() - started
    print("synthetic setup resumed", file=sys.stderr, flush=True)


def process_memory():
    """Current-process OS counters; callers sample outside timed intervals."""
    if sys.platform != "win32":
        return {"available": False, "reason": "Windows process memory counters unavailable"}
    global _MEMORY_API
    if _MEMORY_API is None:
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.argtypes = []
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        query = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        query.restype = wintypes.BOOL
        _MEMORY_API = Counters, kernel.GetCurrentProcess(), query
    counter_type, handle, query = _MEMORY_API
    counters = counter_type()
    counters.cb = ctypes.sizeof(counters)
    if not query(handle, ctypes.byref(counters), counters.cb):
        return {"available": False, "winerror": ctypes.get_last_error()}
    return {
        "available": True,
        "method": "GetProcessMemoryInfo",
        "working_set_bytes": counters.WorkingSetSize,
        "private_bytes": counters.PrivateUsage,
        "peak_working_set_bytes": counters.PeakWorkingSetSize,
        "commit_bytes": counters.PagefileUsage,
        "peak_commit_bytes": counters.PeakPagefileUsage,
    }


class TimedCursor(sqlite3.Cursor):
    statement = ""

    def execute(self, sql, parameters=()):
        self.statement = sql
        self._sql_entry = METER.sql[" ".join(sql.split())[:230]]
        started = time.perf_counter()
        try:
            return super().execute(sql, parameters)
        finally:
            METER.record(sql, time.perf_counter() - started, execute=True, entry=self._sql_entry)

    def fetchone(self):
        started = time.perf_counter()
        try:
            return super().fetchone()
        finally:
            METER.record(self.statement, time.perf_counter() - started, entry=self._sql_entry)

    def executemany(self, sql, parameters):
        self.statement = sql
        self._sql_entry = METER.sql[" ".join(sql.split())[:230]]
        started = time.perf_counter()
        try:
            return super().executemany(sql, parameters)
        finally:
            METER.record(sql, time.perf_counter() - started, execute=True, entry=self._sql_entry)

    def fetchall(self):
        started = time.perf_counter()
        try:
            return super().fetchall()
        finally:
            METER.record(self.statement, time.perf_counter() - started, entry=self._sql_entry)

    def __next__(self):
        started = time.perf_counter()
        try:
            return super().__next__()
        finally:
            # Normalize/group the SQL once in execute(), not once per returned
            # row. Per-row text splitting obscured the production hot paths.
            elapsed = time.perf_counter() - started
            METER.sql_seconds += elapsed
            self._sql_entry[1] += elapsed


class TimedConnection(sqlite3.Connection):
    def execute(self, sql, parameters=()):
        return self.cursor(factory=TimedCursor).execute(sql, parameters)

    def executemany(self, sql, parameters):
        return self.cursor(factory=TimedCursor).executemany(sql, parameters)

    def set_authorizer(self, callback):
        def authorize(action, table, column, database, trigger):
            if action == sqlite3.SQLITE_READ:
                if table in {"SourceOriginals", "Definitions"} and column == "content":
                    METER.archive_reads += 1
                    if METER.stage.startswith("normal."):
                        raise AssertionError("normal_archive_read")
                if table == "JournalEntries" and column == "payload":
                    METER.journal_payload_reads += 1
                    if METER.stage.startswith("normal."):
                        raise AssertionError("normal_journal_payload_read")
                if table == "JournalEntries" and column == "canonical_sha256":
                    METER.journal_digest_reads += 1
                if table in {
                    "JournalEntryFacts",
                    "JournalPostings",
                    "JournalPostingAllocations",
                    "JournalEvents",
                    "JournalFinalizations",
                }:
                    METER.typed_journal_reads += 1
            return callback(action, table, column, database, trigger) if callback is not None else sqlite3.SQLITE_OK

        return super().set_authorizer(authorize)


@contextmanager
def instrumentation():
    connect = sqlite3.connect
    validate = SourceEvidence.model_validate.__func__
    validate_json = SourceEvidence.model_validate_json.__func__
    assemble = extraction_storage._assemble_evidence
    audit_journals = storage_journals.audit_journal_projections

    def timed_connect(*args, **kwargs):
        kwargs.setdefault("factory", TimedConnection)
        connection = connect(*args, **kwargs)
        connection.set_authorizer(None)
        return connection

    def decoder(method):
        def checked(cls, *args, **kwargs):
            METER.decodes += 1
            if METER.stage.startswith("normal."):
                raise AssertionError("normal_evidence_decode")
            return method(cls, *args, **kwargs)

        return checked

    def reconstruction(*args, **kwargs):
        METER.extraction_reconstructions += 1
        if METER.stage.startswith("normal."):
            raise AssertionError("normal_extraction_reconstruction")
        return assemble(*args, **kwargs)

    def journal_audit(*args, **kwargs):
        if METER.stage.startswith("normal."):
            raise AssertionError("normal_full_journal_audit")
        result = audit_journals(*args, **kwargs)
        METER.journal_audits += 1
        return result

    with (
        patch.object(extraction_storage, "_assemble_evidence", reconstruction),
        patch.object(storage_journals, "audit_journal_projections", journal_audit),
        patch.object(sqlite3, "connect", timed_connect),
        # A recording Mock would retain every complete audit input for the
        # entire run and measure the spy's growth instead of the application.
        patch.object(SourceEvidence, "model_validate", new=classmethod(decoder(validate))),
        patch.object(SourceEvidence, "model_validate_json", new=classmethod(decoder(validate_json))),
    ):
        yield


def groups_for(rows, transfer_ids=frozenset()):
    groups = defaultdict(list)
    for source_id, row_id in rows:
        selection = (
            OrdinaryTransferSelection(row_id)
            if row_id in transfer_ids
            else OrdinaryCategorySelection(row_id, "expense:benchmark", "expense")
        )
        groups[source_id].append(selection)
    return tuple(ProfileReviewGroup(source, "cash", tuple(items)) for source, items in sorted(groups.items()))


def prepare(path, shape):
    """Use only public current import/account/review writers for the baseline."""
    if not 0 <= shape.transfer_pairs * 2 <= shape.baseline_entries:
        raise ValueError("transfer_sides_exceed_baseline")
    if shape.observations < shape.baseline_entries + shape.new_entries or shape.sources > shape.observations:
        raise ValueError("synthetic_shape_too_small")
    definition = (ROOT / "devtools/source_fixtures/synthetic-posted-cash-definition.json").read_bytes()
    preferences = Preferences()
    baseline, selected, transfer_ids = [], [], set()
    phases = defaultdict(
        lambda: {"calls": 0, "wall_seconds": 0.0, "cpu_seconds": 0.0, "sql_seconds": 0.0, "sql_count": 0}
    )

    @contextmanager
    def phase(name):
        wall, cpu, sql, count = time.perf_counter(), time.thread_time(), METER.sql_seconds, METER.sql_count
        try:
            yield
        finally:
            values = phases[name]
            values["calls"] += 1
            values["wall_seconds"] += time.perf_counter() - wall
            values["cpu_seconds"] += time.thread_time() - cpu
            values["sql_seconds"] += METER.sql_seconds - sql
            values["sql_count"] += METER.sql_count - count

    started = time.perf_counter()
    with ProfileStore.create(path) as store, store._atomic_write("synthetic_benchmark_setup"):
        store.register_institution(Institution("synthetic", "Synthetic benchmark institution"))
        for account_id in ("cash-a", "cash-b"):
            store.add_financial_account(FinancialAccount(account_id, account_id, "asset", "synthetic"))
        store.add_category_account("expense:benchmark", "Benchmark expense", "expense")
        row_number = 0
        for source_number in range(shape.sources):
            setup_checkpoint(f"source {source_number + 1}/{shape.sources}")
            count = shape.observations // shape.sources + (source_number < shape.observations % shape.sources)
            records, roles = [], []
            for _ in range(count):
                if row_number < shape.transfer_pairs * 2:
                    pair, side = divmod(row_number, 2)
                    amount = 100000 + pair
                    account = "cash-a" if side == 0 else "cash-b"
                    sign = "-" if side == 0 else ""
                    role = "transfer"
                else:
                    amount = 501 + row_number
                    account = "cash-a"
                    sign, role = "-", "ordinary"
                records.append(
                    f"10/01/2026,{account},Synthetic observation {row_number:06d},"
                    f"{sign}${amount // 100}.{amount % 100:02d},Unavailable\n"
                )
                roles.append((row_number, role, account))
                row_number += 1
            source = ("Date,Account,Description,Amount,ReportedBalance\n" + "".join(records)).encode()
            with phase("evidence_production"):
                evidence = build_source_evidence(source, definition, suffix=".csv")
            with phase("source_import"):
                store.import_source(source, definition, evidence, suffix=".csv")
            with phase("account_binding"):
                for account in sorted({account for _number, _role, account in roles}):
                    store.bind_source_account(evidence.source_sha256, account, "opaque", account)
            fingerprint = extraction_fingerprint(evidence).hex()
            for row, (number, role, _account) in zip(evidence.payload.rows, roles, strict=True):
                reference = encode_source_allocation(ExtractionNodeRef(evidence.source_sha256, fingerprint, row.row_id))
                if number < shape.baseline_entries:
                    baseline.append((evidence.source_sha256, reference))
                    if role == "transfer":
                        transfer_ids.add(reference)
                elif number < shape.baseline_entries + shape.new_entries:
                    selected.append((evidence.source_sha256, reference))
            if (source_number + 1) % 100 == 0:
                print(f"generated {source_number + 1}/{shape.sources} synthetic sources", flush=True, file=sys.stderr)
        baseline_entry_count = 0
        for offset in range(0, len(baseline), MAX_BASELINE_BATCH_ROWS):
            batch = baseline[offset : offset + MAX_BASELINE_BATCH_ROWS]
            with phase("baseline_read"):
                setup_checkpoint("baseline read")
                frame = store.profile_review_snapshot(preferences=preferences)
            with phase("baseline_preview"):
                setup_checkpoint("baseline preview")
                preview = store.preview_profile_review_batch(
                    groups_for(batch, transfer_ids),
                    reason="Synthetic baseline confirmation",
                    expected_basis_sha256=frame.basis_sha256,
                    expected_profile_sha256=frame.profile_sha256,
                    preferences=preferences,
                )
            with phase("baseline_post"):
                setup_checkpoint("baseline confirmation")
                result = store.post_profile_review_batch(preview)
            baseline_entry_count += len(result.entry_keys)
        assert baseline_entry_count == shape.baseline_entries
        assert store.connection.execute("SELECT count(*) FROM Sources").fetchone()[0] == shape.sources
        assert store.connection.execute("SELECT count(*) FROM SourceObservations").fetchone()[0] == shape.observations
    return groups_for(selected), time.perf_counter() - started, dict(phases)


def instrument_operations():
    result = {}
    for name, operation in profile_operations().items():

        def timed(store, arguments, cancelled, handler=operation.handler):
            METER.handler_started = time.perf_counter()
            cpu = time.thread_time()
            profiler = cProfile.Profile() if METER.stage in PROFILE_STAGES else None
            if profiler:
                profiler.enable()
            try:
                return handler(store, arguments, cancelled)
            finally:
                if profiler:
                    profiler.disable()
                    CPU_PROFILES.append(
                        {
                            "stage": METER.stage,
                            "functions": [
                                {
                                    "function": (
                                        entry.code
                                        if isinstance(entry.code, str)
                                        else f"{Path(entry.code.co_filename).name}:{entry.code.co_firstlineno}:{entry.code.co_name}"
                                    ),
                                    "calls": entry.callcount,
                                    "self_seconds": entry.inlinetime,
                                    "cumulative_seconds": entry.totaltime,
                                }
                                for entry in sorted(profiler.getstats(), key=lambda item: item.totaltime, reverse=True)[
                                    :35
                                ]
                            ],
                        }
                    )
                METER.handler_seconds = time.perf_counter() - METER.handler_started
                METER.handler_cpu_seconds = time.thread_time() - cpu

        result[name] = replace(operation, handler=timed)
    result["guard.archive"] = ProfileOperation(_archive_probe)
    result["guard.journal"] = ProfileOperation(_journal_probe)
    result["guard.envelope"] = ProfileOperation(_envelope_probe)
    return result


def _archive_probe(store, _arguments, _cancelled):
    return store.connection.execute("SELECT content FROM SourceOriginals LIMIT 1").fetchone()


def _journal_probe(store, _arguments, _cancelled):
    columns = {row[1] for row in store.connection.execute("PRAGMA table_info(JournalEntries)")}
    assert "payload" not in columns
    checksum = store.connection.execute("SELECT canonical_sha256 FROM JournalEntries LIMIT 1").fetchone()
    assert checksum is not None and type(checksum[0]) is bytes and len(checksum[0]) == 32
    return True


def _envelope_probe(_store, _arguments, _cancelled):
    return SourceEvidence.model_validate_json(b"{}")


def guard_probes(service):
    for name in ("archive", "envelope"):
        METER.reset("normal.guard")
        try:
            service.submit("guard." + name).result(30)
        except (sqlite3.DatabaseError, AssertionError):
            continue
        raise AssertionError("benchmark_guard_did_not_refuse_" + name)
    METER.reset("normal.guard.journal")
    assert service.submit("guard.journal").result(30).value is True
    assert METER.journal_digest_reads > 0 and METER.journal_payload_reads == 0


def call(service, stage, method, args=(), kwargs=None, *, write=False, expected=None):
    METER.reset("normal." + stage)
    memory_before = process_memory()
    started, cpu = time.perf_counter(), time.process_time()
    outcome = service.submit(
        "store.write" if write else "store.read", StoreCommand(method, args, kwargs or {}), expected=expected
    ).result(timeout=3600)
    measurement = METER.result(time.perf_counter() - started, time.process_time() - cpu)
    measurement["memory_before"] = memory_before
    measurement["memory_after"] = process_memory()
    assert outcome.current and outcome.publication_error is None
    assert not any(
        measurement[key]
        for key in (
            "evidence_decodes",
            "extraction_reconstructions",
            "archive_read_authorizations",
            "journal_payload_read_authorizations",
            "completed_journal_audits",
        )
    )
    print(
        f"{stage}: {measurement['wall_seconds']:.3f}s, {measurement['sql_count']} SQL calls",
        file=sys.stderr,
        flush=True,
    )
    return outcome, measurement


def summarize(samples):
    groups = defaultdict(list)
    for sample in samples:
        groups[sample["stage"]].append(sample)
    return {
        name: {
            "samples": len(items),
            "median_seconds": statistics.median(item["wall_seconds"] for item in items),
            "p95_seconds": sorted(item["wall_seconds"] for item in items)[math.ceil(len(items) * 0.95) - 1],
            "max_sql_count": max(item["sql_count"] for item in items),
            "median_sql_seconds": statistics.median(item["sql_seconds"] for item in items),
        }
        for name, items in groups.items()
    }


def run(shape, *, repeats=5, read_repeats=5):
    samples, admissions, roundtrips = [], [], []
    resolution_roundtrips = []
    memory_boundaries = [{"stage": "before_generation", "memory": process_memory()}]
    expense_baseline = sum(501 + number for number in range(shape.transfer_pairs * 2, shape.baseline_entries))
    expense_added = sum(
        501 + number for number in range(shape.baseline_entries, shape.baseline_entries + shape.new_entries)
    )
    with tempfile.TemporaryDirectory(prefix="parsetrail-synthetic-c9-") as directory, instrumentation():
        root = Path(directory)
        METER.reset("setup")
        baseline = root / "generated-baseline.db"
        groups, setup_seconds, setup_phases = prepare(baseline, shape)
        memory_boundaries.append({"stage": "after_generation", "memory": process_memory()})
        print(f"completed synthetic baseline in {setup_seconds:.3f}s", file=sys.stderr, flush=True)
        for repeat in range(repeats):
            # Only this invocation's freshly generated baseline is copied.
            METER.reset("fixture_copy")
            path = root / f"repeat-{repeat}.db"
            shutil.copyfile(baseline, path)
            METER.reset("admission")
            admission_memory = process_memory()
            started = time.perf_counter()
            preferences_paths = PreferencesPaths(
                root / f"repeat-{repeat}-preferences.json", root / "app-settings.json", root / "machine-settings.json"
            )
            save_preferences(preferences_paths, Preferences())
            service = ProfileService(path, instrument_operations(), preferences_paths=preferences_paths)
            try:
                service.ready.result(3600)
                admission_seconds = time.perf_counter() - started
                print(f"completed admission in {admission_seconds:.3f}s", file=sys.stderr, flush=True)
                admissions.append(
                    {
                        "seconds": admission_seconds,
                        "evidence_decodes": METER.decodes,
                        "extraction_reconstructions": METER.extraction_reconstructions,
                        "archive_read_authorizations": METER.archive_reads,
                        "journal_payload_read_authorizations": METER.journal_payload_reads,
                        "journal_digest_read_authorizations": METER.journal_digest_reads,
                        "typed_journal_read_authorizations": METER.typed_journal_reads,
                        "completed_journal_audits": METER.journal_audits,
                        "memory_before": admission_memory,
                        "memory_after": process_memory(),
                    }
                )
                assert (
                    METER.extraction_reconstructions >= shape.sources
                    and METER.archive_reads > 0
                    and METER.journal_payload_reads == 0
                    and METER.journal_digest_reads > 0
                    and METER.typed_journal_reads > 0
                    and METER.journal_audits > 0
                )
                guard_probes(service)
                for _ in range(read_repeats):
                    frame, metric = call(
                        service, "review", "profile_review_snapshot", kwargs={"preferences": Preferences()}
                    )
                    assert len(frame.value.rows) == shape.observations
                    samples.append(metric)
                    transfers, metric = call(
                        service, "transfers", "prepare_transfer_resolutions", kwargs={"preferences": Preferences()}
                    )
                    assert len(transfers.value.snapshot.candidates) == shape.transfer_pairs
                    metric["result_counts"] = {
                        "transport_items": len(transfers.value.snapshot.items),
                        "candidate_edges": len(transfers.value.snapshot.candidates),
                        "eligible_raw_rows_in_fixture": shape.observations - shape.baseline_entries,
                    }
                    samples.append(metric)
                    pairs = tuple((pair.outgoing_id, pair.incoming_id) for pair in transfers.value.ready_pairs)
                    assert len(pairs) == shape.transfer_pairs
                    transfer_preview, metric = call(
                        service,
                        "transfer_preview",
                        "preview_transfer_resolutions",
                        (transfers.value, pairs),
                        {"reason": "Synthetic exact transfer relationships"},
                    )
                    assert transfer_preview.value.link_only_count == shape.transfer_pairs
                    assert transfer_preview.value.new_entry_count == 0
                    samples.append(metric)
                    preview, metric = call(
                        service,
                        "preview",
                        "preview_profile_review_batch",
                        (groups,),
                        {
                            "reason": "Synthetic 1562-row confirmation",
                            "expected_basis_sha256": frame.value.basis_sha256,
                            "expected_profile_sha256": frame.value.profile_sha256,
                            "preferences": Preferences(),
                        },
                    )
                    assert len(preview.value.entries) == shape.new_entries
                    samples.append(metric)
                started = time.perf_counter()
                linked, metric = call(
                    service,
                    "transfer_post",
                    "post_transfer_resolutions",
                    (transfer_preview.value,),
                    write=True,
                    expected=transfer_preview.token,
                )
                assert len(linked.value.links) == shape.transfer_pairs and linked.value.added_entry_keys == ()
                assert not linked.value.already_saved
                samples.append(metric)
                resolved, metric = call(
                    service,
                    "transfer_refresh",
                    "prepare_transfer_resolutions",
                    kwargs={"preferences": Preferences()},
                    expected=linked.token,
                )
                assert len(resolved.value.snapshot.links) == shape.transfer_pairs
                assert resolved.value.ready_pairs == () and resolved.value.snapshot.candidates == ()
                resolution_roundtrips.append(time.perf_counter() - started)
                samples.append(metric)
                linked_retry, metric = call(
                    service,
                    "transfer_retry",
                    "post_transfer_resolutions",
                    (transfer_preview.value,),
                    write=True,
                    expected=resolved.token,
                )
                assert linked_retry.value.already_saved and linked_retry.token.revision == resolved.token.revision
                samples.append(metric)
                # Link confirmation advances the global basis. Capture a new
                # Review frame and preview before its independent confirmation.
                frame, metric = call(
                    service,
                    "review_after_resolution",
                    "profile_review_snapshot",
                    kwargs={"preferences": Preferences()},
                )
                samples.append(metric)
                preview, metric = call(
                    service,
                    "preview_after_resolution",
                    "preview_profile_review_batch",
                    (groups,),
                    {
                        "reason": "Synthetic 1562-row confirmation",
                        "expected_basis_sha256": frame.value.basis_sha256,
                        "expected_profile_sha256": frame.value.profile_sha256,
                        "preferences": Preferences(),
                    },
                )
                samples.append(metric)
                roundtrip = time.perf_counter()
                saved, metric = call(
                    service, "post", "post_profile_review_batch", (preview.value,), write=True, expected=preview.token
                )
                assert len(saved.value.entry_keys) == shape.new_entries and not saved.value.already_posted
                samples.append(metric)
                refreshed, metric = call(
                    service,
                    "refresh",
                    "profile_review_snapshot",
                    kwargs={"preferences": Preferences()},
                    expected=saved.token,
                )
                samples.append(metric)
                roundtrips.append(time.perf_counter() - roundtrip)
                selected = {selection.row_id for group in groups for selection in group.selections}
                assert all(not row.pending for row in refreshed.value.rows if row.row_id in selected)
                retry, metric = call(
                    service,
                    "retry",
                    "post_profile_review_batch",
                    (preview.value,),
                    write=True,
                    expected=refreshed.token,
                )
                assert retry.value.already_posted and retry.token.revision == refreshed.token.revision
                samples.append(metric)
            finally:
                assert service.close(3600)
            memory_boundaries.append({"stage": f"repeat_{repeat}_after_service_close", "memory": process_memory()})
            METER.reset("recovery_audit")
            with ProfileStore.open(path, read_only=True) as verified:
                assert (
                    METER.extraction_reconstructions >= shape.sources
                    and METER.archive_reads > 0
                    and METER.journal_payload_reads == 0
                    and METER.journal_digest_reads > 0
                    and METER.typed_journal_reads > 0
                    and METER.journal_audits > 0
                )
                assert verified.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == (
                    shape.baseline_entries + shape.new_entries
                )
                assert (
                    verified.connection.execute(
                        "SELECT sum(p.amount_minor) FROM JournalPostings p JOIN Accounts a ON a.id=p.account_id WHERE a.key='expense:benchmark'"
                    ).fetchone()[0]
                    == expense_baseline + expense_added
                )
                clearing = verified.connection.execute(
                    "SELECT count(*),count(DISTINCT p.entry_id),coalesce(sum(p.amount_minor),0),"
                    "coalesce(sum(abs(p.amount_minor)),0) FROM JournalPostings p JOIN Accounts a ON a.id=p.account_id "
                    "WHERE a.key='internal:transfer-clearing:USD'"
                ).fetchone()
                assert clearing == (
                    shape.transfer_pairs * 2,
                    shape.transfer_pairs * 2,
                    0,
                    2 * sum(100000 + pair for pair in range(shape.transfer_pairs)),
                )
                if shape.transfer_pairs:
                    assert verified.connection.execute(
                        "SELECT 1 FROM Accounts WHERE key='internal:transfer-clearing:USD'"
                    ).fetchone() == (1,)
                assert verified.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone()[0] == (
                    shape.transfer_pairs * 2
                )
                assert (
                    verified.connection.execute("SELECT count(*) FROM TransferResolutionLinks").fetchone()[0]
                    == shape.transfer_pairs
                )
            memory_boundaries.append({"stage": f"repeat_{repeat}_after_recovery", "memory": process_memory()})
            print(f"completed synthetic benchmark repeat {repeat + 1}/{repeats}", flush=True, file=sys.stderr)
        return {
            "shape": asdict(shape),
            "platform": sys.platform,
            "sqlite_version": sqlite3.sqlite_version,
            "python_version": sys.version.split()[0],
            "setup_seconds": setup_seconds,
            "setup_control_pause_seconds": SETUP_PAUSE_SECONDS,
            "admissions": admissions,
            "setup_phases": setup_phases,
            "memory_boundaries": memory_boundaries,
            "exact_money": {
                "baseline_expense_minor": expense_baseline,
                "added_expense_minor": expense_added,
                "transfer_net_minor": 0,
                "transfer_sides": shape.transfer_pairs * 2,
                "transfer_clearing_abs_minor": 2 * sum(100000 + pair for pair in range(shape.transfer_pairs)),
                "posting_date": "2026-10-01",
            },
            "summary": summarize(samples),
            "samples": samples,
            "cpu_profiles": CPU_PROFILES,
            "profiled_stages": sorted(PROFILE_STAGES),
            "guards": {
                "archive_probe_refused": True,
                "normalized_journal_probe_allowed": True,
                "retired_journal_payload_absent": True,
                "envelope_probe_refused": True,
                "postwrite_full_recovery_audit": True,
            },
            "post_and_refresh_seconds": roundtrips,
            "post_and_refresh_p95_seconds": sorted(roundtrips)[math.ceil(len(roundtrips) * 0.95) - 1],
            "resolution_post_and_refresh_seconds": resolution_roundtrips,
            "resolution_post_and_refresh_p95_seconds": sorted(resolution_roundtrips)[
                math.ceil(len(resolution_roundtrips) * 0.95) - 1
            ],
            "limits": [
                "Headless actor result delivery; native paint/event-loop latency is not measured.",
                "Warm reads include the first read after full admission; no discarded slow samples.",
                "SQL elapsed includes execute/fetch and row materialization; instrumentation adds overhead.",
                "SQL counts are driver execute/executemany calls; trigger work is timed inside each write call.",
                "Extraction reconstructions count full evidence assembly from SQL; evidence_decodes counts explicit model validation calls.",
                "Completed journal audits count successful independent normalized-record validation; digest/typed read authorizations count SQL column access, not returned rows.",
                "Memory uses current-process Windows OS counters at boundaries outside timed intervals; peaks cover process lifetime.",
                f"Cash CSV sources, two synthetic financial accounts, {shape.transfer_pairs} distinct-amount transfer pairs.",
                "All observations have explicit account bindings; unselected observations remain unposted.",
            ],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--scale", type=int, choices=(1, 2), default=1)
    parser.add_argument("--setup-pause-file", type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--read-repeats", type=int, default=5)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--profile-stage",
        action="append",
        choices=(
            "review",
            "transfers",
            "preview",
            "post",
            "refresh",
            "retry",
            "transfer_preview",
            "transfer_post",
            "transfer_refresh",
        ),
    )
    arguments = parser.parse_args()
    if arguments.repeats < 1 or arguments.read_repeats < 1:
        parser.error("repeat counts must be positive")
    if arguments.smoke and arguments.scale != 1:
        parser.error("use --scale 2 without --smoke for the full growth validation")
    shape = make_shape(scale=arguments.scale, smoke=arguments.smoke)
    global PROFILE_STAGES
    PROFILE_STAGES = frozenset("normal." + stage for stage in arguments.profile_stage or ())
    global SETUP_PAUSE_FILE
    SETUP_PAUSE_FILE = arguments.setup_pause_file.resolve() if arguments.setup_pause_file else None
    report = run(shape, repeats=arguments.repeats, read_repeats=arguments.read_repeats)
    encoded = json.dumps(report, indent=2)
    if arguments.output:
        arguments.output.write_text(encoded + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "shape": report["shape"],
                "summary": report["summary"],
                "post_and_refresh_p95_seconds": report["post_and_refresh_p95_seconds"],
                "resolution_post_and_refresh_p95_seconds": report["resolution_post_and_refresh_p95_seconds"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
