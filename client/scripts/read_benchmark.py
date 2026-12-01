"""Read-only, aggregate-only actor benchmark for an explicitly supplied profile.

Run with the locked client interpreter and desired source runtime on PYTHONPATH.
No profile/catalog/preferences are discovered; all data paths must be explicit.
SQL statements and financial values are never emitted. Native painting and writes
are intentionally separate verification journeys.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import median
from time import perf_counter

from parsetrail.core.preferences import PreferencesPaths, load_preferences
from parsetrail.core.profile_service import ProfileOperation, ProfileService
from parsetrail.core.profile_store import SCHEMA_VERSION, ProfileStore
from parsetrail.core.report_drilldown import reviewed_entry_drilldown_from_store


def peak_working_set():
    if os.name != "nt":
        return None

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [
            (name, ctypes.c_size_t)
            for name in (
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

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return counters.PeakWorkingSetSize


def run(profile, preferences_paths, *, samples=20, cold=5):
    selected_preferences = load_preferences(preferences_paths)
    counts = Counter()

    def handler(store, name, cancelled):
        counts.clear()

        def trace(query):
            counts[query.lstrip().partition(" ")[0].upper()] += 1

        store.connection.set_trace_callback(trace)
        try:
            if name == "review":
                return store.profile_review_snapshot(preferences=selected_preferences, cancelled=cancelled)
            if name == "transfers":
                return store.prepare_transfer_resolutions(preferences=selected_preferences, cancelled=cancelled)
            if name == "positions":
                return store.account_positions(as_of=date(2026, 11, 27))
            if name == "reconciliation":
                return store.reconciliation_snapshot()
            if name == "empty_report":
                return store.reviewed_category_summary(kind="expense", start=date(2099, 1, 1), end=date(2099, 2, 1))
            if name == "empty_drilldown":
                return reviewed_entry_drilldown_from_store(
                    store, "builtin:loan-interest", start=date(2099, 1, 1), end=date(2099, 2, 1)
                )
            raise ValueError("unknown benchmark case")
        finally:
            store.connection.set_trace_callback(None)

    def service():
        return ProfileService(
            profile,
            {"measure": ProfileOperation(handler)},
            preferences_paths=preferences_paths,
            store_factory=lambda path: ProfileStore.open(path, read_only=True, audit=False),
        )

    cold_ms = []
    for _ in range(cold):
        actor = service()
        try:
            started = perf_counter()
            actor.ready.result(600)
            cold_ms.append(1000 * (perf_counter() - started))
        finally:
            if not actor.close(30):
                raise RuntimeError("benchmark_actor_not_closed")
    actor = service()
    measurements = {}
    try:
        actor.ready.result(600)
        for name in ("review", "transfers", "positions", "reconciliation", "empty_report", "empty_drilldown"):
            timings, queries, digests = [], [], set()
            for _ in range(samples):
                started = perf_counter()
                result = actor.submit("measure", name).result(600).value
                timings.append(1000 * (perf_counter() - started))
                queries.append(dict(counts))
                # Hash outside the timed actor path; retain no financial values.
                digests.add(hashlib.sha256(repr(result).encode()).hexdigest())
            ordered = sorted(timings)
            measurements[name] = {
                "samples": samples,
                "p50_ms": median(timings),
                "p95_ms": ordered[max(0, (95 * samples + 99) // 100 - 1)],
                "all_ms": timings,
                "query_counts": queries,
                "distinct_result_hashes": len(digests),
            }
    finally:
        if not actor.close(30):
            raise RuntimeError("benchmark_actor_not_closed")
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "schema": SCHEMA_VERSION,
        "read_only": True,
        "cold_admission_ms": cold_ms,
        "cold_admission_includes_full_audit": selected_preferences.full_startup_audit,
        "cases": measurements,
        "peak_process_working_set_bytes": peak_working_set(),
        "limits": "actor reads only; SQL tracing overhead included; no paint or write latency",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--profile-settings", type=Path, required=True)
    parser.add_argument("--app-settings", type=Path, required=True)
    parser.add_argument("--machine-settings", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--cold", type=int, default=5)
    args = parser.parse_args()
    if not args.profile.is_file() or args.samples < 1 or args.cold < 1:
        parser.error("explicit existing profile, scoped settings paths and positive sample counts required")
    preferences_paths = PreferencesPaths(args.profile_settings, args.app_settings, args.machine_settings).resolved()
    result = run(args.profile.resolve(), preferences_paths, samples=args.samples, cold=args.cold)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
    print(json.dumps({"schema": result["schema"], "cases": len(result["cases"]), "status": "complete"}))


if __name__ == "__main__":
    main()
