"""Windows synthetic native journey timing; no authority shortcuts or default paths.

Fixtures use the existing test catalog/workspace helper. Every batch writes a new
same-format clone of a closed synthetic template. Qt paint markers do not measure
the desktop compositor's eventual presentation. Run final samples only after the
integrator signals the service implementation is stable.
Requires the repository's test fixtures and locked client dependencies.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from datetime import date, timedelta
from functools import wraps
from pathlib import Path

PROCESS_STARTED = time.perf_counter()
ROOT = Path(__file__).resolve().parents[2]
SCRATCH = (ROOT / "scratch").resolve()
sys.path[:0] = [str(ROOT), str(ROOT / "client"), str(ROOT / "client/src")]
os.environ["QT_QPA_PLATFORM"] = "windows"
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"


def located(value):
    path = Path(value).resolve()
    if not path.is_relative_to(SCRATCH):
        raise ValueError("Explicit benchmark paths must be below repository scratch")
    return path


def runtime_fingerprint():
    digest = hashlib.sha256()
    for folder in ("core", "gui"):
        for source in sorted((ROOT / "client/src/parsetrail" / folder).rglob("*.py")):
            digest.update(str(source.relative_to(ROOT)).encode())
            digest.update(source.read_bytes())
    return digest.hexdigest()


def prepare(directory, count):
    from parsetrail.core.profile_store import FinancialAccount, ProfileStore
    from parsetrail.core.source_pipeline import build_source_evidence
    from tests.institution_helpers import add_test_financial_account
    from tests.test_workspace_window import DEFINITION, _workspace

    directory.mkdir(parents=True, exist_ok=False)
    workspace = _workspace(directory)
    records = ["Date,Account,Description,Amount,ReportedBalance\n"]
    total_minor = 0
    for index in range(count):
        day = date(1999, 1, 1) + timedelta(days=index)
        minor = 100 + index % 99
        total_minor += minor
        records.append(f"{day:%m/%d/%Y},Checking A,Benchmark Cafe,-${minor // 100}.{minor % 100:02d},$0.00\n")
    raw = "".join(records).encode()
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        add_test_financial_account(store, FinancialAccount("cash", "Public synthetic checking", "asset", "synthetic"))
        store.add_category_account("expense:benchmark", "Benchmark meals", "expense")
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        schema = store.connection.execute("PRAGMA user_version").fetchone()[0]
        assert store.connection.execute("SELECT count(*) FROM SourceObservations").fetchone()[0] == count
        assert not store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
    assert not workspace.profile_path.with_name(workspace.profile_path.name + "-wal").exists()
    metadata = {
        "public_synthetic": True,
        "schema": schema,
        "rows": count,
        "sources": 1,
        "expense_minor": total_minor,
        "source_sha256": evidence.source_sha256,
        "row_amounts": {row.row_id: row.amount.minor for row in evidence.payload.rows},
        "trusted_keys": {key: value.hex() for key, value in workspace.catalog_cache.trusted_keys.items()},
        "opening": "unknown",
    }
    (directory / "fixture.json").write_text(json.dumps(metadata, indent=2))
    return {"directory": str(directory), "rows": count, "schema": schema, "expense_minor": total_minor}


def prepare_transfers(inputs):
    from parsetrail.core.preferences import PreferencesPaths
    from parsetrail.core.profile_store import FinancialAccount, ProfileStore
    from parsetrail.core.source_pipeline import build_source_evidence
    from parsetrail.core.workspace import Workspace
    from tests.institution_helpers import add_test_financial_account
    from tests.test_workspace_window import DEFINITION

    source = inputs / "read-10000"
    directory = inputs / "transfers-10006"
    directory.mkdir(parents=True, exist_ok=False)
    assert not (source / "fresh.db-wal").exists()
    shutil.copy2(source / "fresh.db", directory / "fresh.db")
    shutil.copy2(source / "preferences.json", directory / "preferences.json")
    for filename in ("app-settings.json", "machine-settings.json"):
        if (source / filename).exists():
            shutil.copy2(source / filename, directory / filename)
    metadata = json.loads((source / "fixture.json").read_text())
    workspace = Workspace(
        directory / "fresh.db",
        source / "catalog",
        trusted_keys={key: bytes.fromhex(value) for key, value in metadata["trusted_keys"].items()},
        preferences_paths=PreferencesPaths(
            directory / "preferences.json", directory / "app-settings.json", directory / "machine-settings.json"
        ),
    )
    raw = (
        b"Date,Account,Description,Amount,ReportedBalance\n"
        b"11/10/2026,Checking A,Ready transfer sent,-$250.00,$0.00\n"
        b"11/11/2026,Savings B,Ready transfer received,$250.00,$0.00\n"
        b"11/15/2026,Checking A,Competing transfer sent,-$100.00,$0.00\n"
        b"11/16/2026,Savings B,Possible receipt one,$100.00,$0.00\n"
        b"11/16/2026,Reserve C,Possible receipt two,$100.00,$0.00\n"
        b"11/20/2026,Checking A,Missing counterpart,-$75.00,$0.00\n"
    )
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        add_test_financial_account(store, FinancialAccount("savings", "Public synthetic savings", "asset", "synthetic"))
        add_test_financial_account(store, FinancialAccount("reserve", "Public synthetic reserve", "asset", "synthetic"))
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        for identity, identifier in (("Checking A", "cash"), ("Savings B", "savings"), ("Reserve C", "reserve")):
            store.bind_source_account(evidence.source_sha256, identity, "opaque", identifier)
        preferences = workspace.preferences()
        for row in evidence.payload.rows:
            store.post_unresolved_transfer(
                row.row_id,
                preferences=preferences,
                expected_basis_sha256=store.resolution_snapshot(preferences=preferences).basis_sha256,
                reason="Public synthetic transfer leg checked",
            )
        plan = store.prepare_transfer_resolutions(preferences=preferences)
        assert len(plan.ready_pairs) == 1 and len(plan.conflicts) == 2 and len(plan.missing_item_ids) == 1
    metadata.update(
        rows=10006,
        sources=2,
        catalog_dir=str(source / "catalog"),
        transfer_fixture=True,
        expected_ready=1,
        expected_conflicts=2,
        expected_missing=1,
        expected_transfer_item_ids=sorted(item.id for item in plan.snapshot.items),
        transfer_row_amounts={row.row_id: row.amount.minor for row in evidence.payload.rows},
    )
    (directory / "fixture.json").write_text(json.dumps(metadata, indent=2))
    return directory


class Trace:
    def __init__(self):
        self.events = []
        self.operations = []
        self.sql = Counter()
        self.evidence_verifications = Counter()
        self.local = threading.local()

    def mark(self, name, **details):
        event = {"event": name, "t": time.perf_counter(), "thread": threading.get_ident(), **details}
        self.events.append(event)
        return event

    def statement(self, sql):
        verb = sql.lstrip().split(None, 1)[0].upper() if sql.strip() else "EMPTY"
        stack = getattr(self.local, "stack", ())
        self.sql[(stack[-1] if stack else "actor", verb)] += 1
        if verb == "SELECT":
            lowered = sql.casefold()
            if "content" in lowered and any(
                table in lowered for table in ("sources", "definitions", "evidencesnapshots")
            ):
                self.mark("archive.content.select", operation=stack[-1] if stack else "actor")

    @contextmanager
    def operation(self, name, connection=None):
        stack = getattr(self.local, "stack", None)
        if stack is None:
            stack = self.local.stack = []
        if connection is not None:
            connection.set_trace_callback(self.statement)
        stack.append(name)
        started = time.perf_counter()
        try:
            yield
        finally:
            ended = time.perf_counter()
            stack.pop()
            self.operations.append(
                {
                    "name": name,
                    "start": started,
                    "end": ended,
                    "ms": (ended - started) * 1000,
                    "thread": threading.get_ident(),
                }
            )

    def sql_counts(self):
        return {f"{name}:{verb}": value for (name, verb), value in self.sql.items()}


def wait(app, condition, *, timeout=180):
    deadline = time.perf_counter() + timeout
    while not condition():
        app.processEvents()
        if time.perf_counter() > deadline:
            raise TimeoutError("Native benchmark did not settle within its explicit limit")
        time.sleep(0.001)
    app.processEvents()


def process_memory():
    import ctypes
    from ctypes import wintypes

    class Memory(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("page_faults", wintypes.DWORD),
            *[
                (name, ctypes.c_size_t)
                for name in (
                    "peak_working_set",
                    "working_set",
                    "peak_paged",
                    "paged",
                    "peak_nonpaged",
                    "nonpaged",
                    "pagefile",
                    "peak_pagefile",
                    "private",
                )
            ],
        ]

    values = Memory()
    values.cb = ctypes.sizeof(values)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Memory), wintypes.DWORD]
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(values), values.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return {
        "peak_working_set_bytes": values.peak_working_set,
        "working_set_bytes": values.working_set,
        "private_bytes": values.private,
        "includes_benchmark_metadata": True,
    }


def run(case, template, directory, samples, size):
    from parsetrail.core.preferences import PreferencesPaths

    source_fingerprint = runtime_fingerprint()
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui import global_review as global_module
    from parsetrail.gui import transfer_workspace as transfer_module
    from parsetrail.gui.profile_jobs import _JOBS, _SERVICES, finish_profile_jobs
    from parsetrail.gui.workspace_admission import admit_workspace
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, qVersion
    from PySide6.QtGui import QFont
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QPlainTextEdit
    from shiboken6 import isValid

    metadata = json.loads((template / "fixture.json").read_text())
    assert metadata["public_synthetic"] and metadata["rows"] in (1562, 10000, 10006)
    directory.mkdir(parents=True, exist_ok=False)
    assert not (template / "fresh.db-wal").exists()
    shutil.copy2(template / "fresh.db", directory / "fresh.db")
    shutil.copy2(template / "preferences.json", directory / "preferences.json")
    for filename in ("app-settings.json", "machine-settings.json"):
        if (template / filename).exists():
            shutil.copy2(template / filename, directory / filename)
    descriptor_started = time.perf_counter()
    workspace = Workspace(
        directory / "fresh.db",
        located(metadata.get("catalog_dir", template / "catalog")),
        trusted_keys={key: bytes.fromhex(value) for key, value in metadata["trusted_keys"].items()},
        preferences_paths=PreferencesPaths(
            directory / "preferences.json", directory / "app-settings.json", directory / "machine-settings.json"
        ),
    )
    workspace.presentation_path("review-descriptions.json").write_text(
        json.dumps({"mode": "exact", "preset": "standard"})
    )
    workspace.verify_local_configuration()
    descriptor_ms = (time.perf_counter() - descriptor_started) * 1000
    trace = Trace()
    original_verified = ProfileStore._verified_saved_import

    @wraps(original_verified)
    def verified(*args, **kwargs):
        stack = getattr(trace.local, "stack", ())
        phase = stack[-1] if stack else "admission_or_check"
        trace.evidence_verifications[phase] += 1
        trace.mark("evidence.verification", operation=phase)
        return original_verified(*args, **kwargs)

    ProfileStore._verified_saved_import = staticmethod(verified)
    for name in (
        "ordinary_change_snapshot",
        "preview_ordinary_changes",
        "post_ordinary_changes",
        "document_summaries",
        "prepare_transfer_resolutions",
    ):
        original = getattr(ProfileStore, name)

        @wraps(original)
        def measured(store, *args, _name=name, _original=original, **kwargs):
            with trace.operation("store." + _name, store.connection):
                return _original(store, *args, **kwargs)

        setattr(ProfileStore, name, measured)

    class TimedReview(global_module.GlobalReview):
        def _completed(self, key, result):
            label = key[0] if isinstance(key, tuple) else key
            trace.mark("gui.completed.begin", key=label)
            with trace.operation("gui.completed." + str(label)):
                super()._completed(key, result)
            trace.mark("gui.completed.end", key=label)

        def _filter(self, *args):
            with trace.operation("gui.projection"):
                return super()._filter(*args)

    global_module.GlobalReview = TimedReview

    class TimedTransfers(transfer_module.TransferWorkspace):
        def _completed(self, key, result):
            trace.mark("gui.completed.begin", key=key)
            with trace.operation("gui.completed." + str(key)):
                super()._completed(key, result)
            trace.mark("gui.completed.end", key=key)

        def _render(self, *args):
            with trace.operation("gui.projection"):
                return super()._render(*args)

        def _render_prepared(self):
            with trace.operation("gui.prepared_projection"):
                return super()._render_prepared()

    transfer_module.TransferWorkspace = TimedTransfers
    imported_at = time.perf_counter()
    app = QApplication([])
    app.setFont(QFont("Segoe UI", 9))
    assert app.platformName() == "windows"
    open_started = time.perf_counter()
    controller = admit_workspace(workspace)
    admitted_at = time.perf_counter()
    window_started = time.perf_counter()
    window = WorkspaceWindow(workspace, profile_jobs=controller)
    window.setWindowTitle("ParseTrail â€” Public synthetic performance benchmark")
    window.resize(*(int(value) for value in size.split("x")))
    window.show()
    window.raise_()
    window.activateWindow()
    window.navigation.setCurrentRow(window.TRANSFERS if case == "transfers" else window.REVIEW)
    view = window._transfers_view if case == "transfers" else window._global_review
    main_thread = threading.get_ident()

    def settled():
        return (
            not window.inventory_pending
            and not window.profile_jobs.pending
            and not view.jobs.pending
            and view.snapshot is not None
            and (not view._dirty if case == "transfers" else view._loaded_revision is not None)
        )

    def paint(label, *, expand=True, capture=False):
        if case != "transfers" and expand and view.model.rowCount():
            view.table.expand(view.model.index(0, 0))
        app.processEvents()
        began = time.perf_counter()
        view.table.viewport().repaint()
        pixmap = window.grab()
        ended = time.perf_counter()
        assert not pixmap.isNull() and window.isVisible()
        exposed = bool(window.windowHandle() and window.windowHandle().isExposed())
        assert exposed, "Native benchmark window was not exposed; do not qualify this sample as visible paint"
        trace.mark("gui.paint.complete", label=label, qt_exposed=exposed, device_pixel_ratio=pixmap.devicePixelRatio())
        if capture:
            assert pixmap.save(str(directory / (label + ".png")))
        return ended, (ended - began) * 1000

    wait(app, settled)
    if case == "transfers":
        assert {item.id for item in view.snapshot.items} == set(
            metadata["expected_transfer_item_ids"]
        ) and view.snapshot.candidate_limit_reason is None
        assert (
            len(view.plan.ready_pairs) == 1 and len(view.plan.conflicts) == 2 and len(view.plan.missing_item_ids) == 1
        )
    else:
        assert len(view.snapshot.rows) == metadata["rows"]
        assert len(view.model.nodes[0].rows) == metadata["rows"]
    cold_end, paint_ms = paint("initial-native", capture=True)
    cold = {
        "window_to_paint_ms": (cold_end - window_started) * 1000,
        "qt_paint_capture_ms": paint_ms,
        "open_admit_and_window_to_paint_ms": (cold_end - open_started) * 1000,
        "explicit_admission_ms": (admitted_at - open_started) * 1000,
        "process_to_paint_ms": (cold_end - PROCESS_STARTED) * 1000,
        "pre_qt_setup_ms": (imported_at - PROCESS_STARTED) * 1000,
        "qt_setup_ms": (open_started - imported_at) * 1000,
        "descriptor_ms": descriptor_ms,
    }
    cold_memory = process_memory()
    warm_reads, projections, selections = [], [], []
    batch = None

    if case in ("read", "transfers"):
        for index in range(samples):
            began = time.perf_counter()
            operation_index = len(trace.operations)
            event_index = len(trace.events)
            view.refresh(force=True)
            wait(app, settled)
            ended, paint_ms = paint("warm-read-" + str(index))
            operations = trace.operations[operation_index:]
            method = "store.prepare_transfer_resolutions" if case == "transfers" else "store.ordinary_change_snapshot"
            reads = [item for item in operations if item["name"] == method]
            completion = next(
                item
                for item in trace.events[event_index:]
                if item["event"] == "gui.completed.begin" and item["key"] == "snapshot"
            )
            assert not any(
                item["event"] in ("archive.content.select", "evidence.verification")
                for item in trace.events[event_index:]
            )
            if case == "transfers":
                assert (
                    {item.id for item in view.snapshot.items} == set(metadata["expected_transfer_item_ids"])
                    and view.snapshot.candidate_limit_reason is None
                    and len(view.plan.ready_pairs) == 1
                    and len(view.plan.conflicts) == 2
                )
            else:
                assert len(view.snapshot.rows) == metadata["rows"] and len(view.model.nodes[0].rows) == metadata["rows"]
            warm_reads.append(
                {
                    "end_to_paint_ms": (ended - began) * 1000,
                    "store_snapshot_ms": sum(item["ms"] for item in reads),
                    "store_to_gui_delivery_ms": (completion["t"] - reads[-1]["end"]) * 1000 if reads else None,
                    "gui_projection_ms": sum(
                        item["ms"]
                        for item in operations
                        if item["name"] in ("gui.projection", "gui.prepared_projection")
                    ),
                    "qt_paint_capture_ms": paint_ms,
                    "actual_snapshot_calls": len(reads),
                    "memory": process_memory(),
                }
            )
        for index in range(samples):
            began = time.perf_counter()
            if case == "transfers":
                view.tabs.setCurrentIndex(1 if index % 2 else 2)
            else:
                view.search.setText("benchmark" if index % 2 else "cafe")
            ended, paint_ms = paint("filter-" + str(index))
            if case == "transfers":
                assert view.table.rowCount() == (3 if index % 2 else 1)
            else:
                assert len(view.model.nodes[0].rows) == metadata["rows"]
            projections.append({"end_to_paint_ms": (ended - began) * 1000, "qt_paint_capture_ms": paint_ms})
        for index in range(samples if case == "read" else 0):
            view.table.selectionModel().clearSelection()
            group_index = view.model.index(0, 0)
            view.table.scrollTo(group_index)
            app.processEvents()
            began = time.perf_counter()
            QTest.mouseClick(view.table.viewport(), Qt.LeftButton, pos=view.table.visualRect(group_index).center())
            ended, paint_ms = paint("select-" + str(index))
            assert len(view.selected_items()) == metadata["rows"] and not view.staged
            selections.append({"end_to_paint_ms": (ended - began) * 1000, "qt_paint_capture_ms": paint_ms})
        view.table.selectionModel().clearSelection()
    elif case == "batch":
        assert metadata["rows"] == 1562
        group_index = view.model.index(0, 0)
        view.table.scrollTo(group_index)
        app.processEvents()
        QTest.mouseClick(view.table.viewport(), Qt.LeftButton, pos=view.table.visualRect(group_index).center())
        view.purpose.setCurrentIndex(view.purpose.findData("expense"))
        view.category.setCurrentIndex(view.category.findData("expense:benchmark"))
        view.reason.setText("Public synthetic exact batch checked")
        assert len(view.selected_items()) == 1562 and view.stage_button.isEnabled()
        QTest.mouseClick(view.stage_button, Qt.LeftButton)
        expected_ids = set(metadata["row_amounts"])
        assert set(view.staged) == expected_ids and view.preview_button.isEnabled()

        class Confirm(QObject):
            def __init__(self):
                super().__init__(window)
                self.preview_painted = self.confirmed = None
                self.error = None
                self.timer = QTimer(self)
                self.timer.setInterval(1)
                self.timer.timeout.connect(self.poll)

            def poll(self):
                dialog = app.activeModalWidget()
                if not isinstance(dialog, QDialog) or dialog.windowTitle() != "Review transaction set":
                    return
                try:
                    box = dialog.findChild(QDialogButtonBox)
                    button = next(button for button in box.buttons() if button.text() == "Confirm and save set")
                    text = dialog.findChild(QPlainTextEdit).toPlainText()
                    assert "Exact financial effects" in text and "Benchmark meals" in text
                    image = dialog.grab()
                    assert not image.isNull()
                    self.preview_painted = time.perf_counter()
                    self.timer.stop()
                    self.confirmed = time.perf_counter()
                    QTest.mouseClick(button, Qt.LeftButton)
                except BaseException as error:
                    self.error = repr(error)
                    self.timer.stop()
                    dialog.reject()

        confirm = Confirm()
        confirm.timer.start()
        batch_event_index = len(trace.events)
        preview_started = time.perf_counter()
        QTest.mouseClick(view.preview_button, Qt.LeftButton)
        wait(app, lambda: confirm.confirmed is not None or confirm.error is not None)
        assert confirm.error is None, confirm.error
        wait(app, lambda: settled() and not view.staged and not view._saved_rows and view.model.rowCount() == 0)
        ended, paint_ms = paint("confirmed-native", capture=True)
        assert all(not item.pending for item in view.snapshot.rows)
        assert {item.row_id for item in view.snapshot.rows} == expected_ids
        assert all(item.row.entry_key for item in view.snapshot.rows)
        assert not any(summary.pending_activity_rows for summary in window._document_summaries.values())
        assert not any(
            item["event"] in ("archive.content.select", "evidence.verification")
            for item in trace.events[batch_event_index:]
        )
        batch = {
            "preview_request_to_modal_paint_ms": (confirm.preview_painted - preview_started) * 1000,
            "confirm_click_to_visible_refresh_ms": (ended - confirm.confirmed) * 1000,
            "qt_paint_capture_ms": paint_ms,
            "confirmed_rows": 1562,
            "exact_expense_minor": metadata["expense_minor"],
        }
        confirm.deleteLater()

    native_memory = process_memory()
    measured_evidence_verifications = dict(trace.evidence_verifications)
    assert gc.isenabled()
    destroyed_threads = []
    window.destroyed.connect(lambda *_: destroyed_threads.append(threading.get_ident()), Qt.DirectConnection)
    view.destroyed.connect(lambda *_: destroyed_threads.append(threading.get_ident()), Qt.DirectConnection)
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    finish_profile_jobs()
    app.processEvents()
    assert not isValid(window) and not isValid(view) and not _JOBS and not _SERVICES
    assert destroyed_threads == [main_thread, main_thread]
    with ProfileStore.open(directory / "fresh.db", read_only=True) as store:
        assert store.connection.execute("PRAGMA user_version").fetchone()[0] == metadata["schema"]
        assert store.connection.execute("SELECT count(*) FROM SourceObservations").fetchone()[0] == metadata["rows"]
        if case == "batch":
            effects = dict(store.connection.execute("SELECT row_id,amount_minor FROM CurrentSourceConsumption"))
            assert effects == metadata["row_amounts"]
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 1562
            positions = store.account_positions(as_of=date.max)
            account = next(account for account in positions.accounts if account.account_id == "cash")
            assert account.position_debit_minor is None and account.opening_minor is None
            assert account.recorded_debit_minor == -metadata["expense_minor"]
            report = store.reviewed_category_summary(kind="expense", start=date(1900, 1, 1), end=date(2100, 1, 1))
            assert report.total_minor == metadata["expense_minor"] and report.reviewed_entry_count == 1562
        elif case == "read":
            assert not store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
        else:
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 6
            assert (
                dict(store.connection.execute("SELECT row_id,amount_minor FROM CurrentSourceConsumption"))
                == metadata["transfer_row_amounts"]
            )
            assert all(
                account.position_debit_minor is None and account.opening_minor is None
                for account in store.account_positions(as_of=date.max).accounts
            )
    assert all(item["thread"] != main_thread for item in trace.operations if item["name"].startswith("store."))
    assert runtime_fingerprint() == source_fingerprint, (
        "Runtime source changed during a measured child; discard this sample"
    )
    revision = subprocess.check_output(
        ["git", "-c", "safe.directory=" + ROOT.as_posix(), "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    output = {
        "public_synthetic": True,
        "schema": metadata["schema"],
        "case": case,
        "size": size,
        "platform": app.platformName(),
        "runtime": {
            "python": platform.python_version(),
            "qt": qVersion(),
            "system": platform.platform(),
            "source_revision": revision,
            "core_gui_sha256": source_fingerprint,
        },
        "rows": metadata["rows"],
        "source_count": metadata["sources"],
        "cold_cache_definition": "fresh process and service admission on a closed same-format clone; OS file caches not flushed",
        "input_events": "Qt software mouse events on the native Windows widgets",
        "cold": cold,
        "warm_reads": warm_reads,
        "filters": projections,
        "selections": selections,
        "batch": batch,
        "cold_memory": cold_memory,
        "native_memory": native_memory,
        "evidence_verifications_before_cleanup": measured_evidence_verifications,
        "sql_counts": trace.sql_counts(),
        "operations": trace.operations,
        "events": trace.events,
        "cleanup": {
            "jobs": len(_JOBS),
            "services": len(_SERVICES),
            "gui_invalidated": not isValid(window),
            "view_invalidated": not isValid(view),
            "destroyed_on_gui_thread": destroyed_threads == [main_thread, main_thread],
            "gc_enabled": gc.isenabled(),
        },
        "sql_trace_events_include_trigger_repetitions": True,
        "measurement": "Qt native repaint + window grab completed; compositor presentation is not measured",
    }
    (directory / "result.json").write_text(json.dumps(output, indent=2))
    print(
        json.dumps(
            {
                "result": str(directory / "result.json"),
                "case": case,
                "rows": metadata["rows"],
                "batch": batch,
                "cleanup": output["cleanup"],
            }
        ),
        flush=True,
    )


def summarize(values):
    ordered = sorted(values)
    return {
        "samples": len(values),
        "p50_ms": statistics.median(values),
        "p95_ms": ordered[max(0, math.ceil(len(values) * 0.95) - 1)],
        "range_ms": [ordered[0], ordered[-1]],
    }


def orchestrate(inputs, output, size, cold_count, warm_count, batch_count):
    if not (inputs / "transfers-10006").exists():
        prepare_transfers(inputs)
    output.mkdir(parents=True, exist_ok=False)
    children = []
    jobs = [("read", inputs / "read-10000", output / f"cold-{i}", 0) for i in range(cold_count)]
    jobs += [("read", inputs / "read-10000", output / "warm", warm_count)]
    jobs += [("read", inputs / "batch-1562", output / "reference-warm-1562", warm_count)]
    jobs += [("transfers", inputs / "transfers-10006", output / "transfers-warm", warm_count)]
    jobs += [("batch", inputs / "batch-1562", output / f"batch-{i}", 0) for i in range(batch_count)]
    for case, template, directory, samples in jobs:
        began = time.perf_counter()
        child = subprocess.run(
            [
                sys.executable,
                __file__,
                "run",
                "--case",
                case,
                "--template",
                str(template),
                "--directory",
                str(directory),
                "--samples",
                str(samples),
                "--size",
                size,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=240,
        )
        wall = (time.perf_counter() - began) * 1000
        log = {
            "case": case,
            "directory": str(directory),
            "raw_exit": child.returncode,
            "process_wall_ms": wall,
            "stdout": child.stdout,
            "stderr": child.stderr,
        }
        children.append(log)
        (output / "children.json").write_text(json.dumps(children, indent=2))
        print(
            json.dumps({"completed": directory.name, "raw_exit": child.returncode, "process_wall_ms": wall}), flush=True
        )
        if child.returncode:
            raise RuntimeError(f"Benchmark child failed; see {output / 'children.json'}")
    results = [json.loads((directory / "result.json").read_text()) for case, template, directory, samples in jobs]
    fingerprints = {value["runtime"]["core_gui_sha256"] for value in results}
    assert len(fingerprints) == 1, "Runtime changed between samples; discard the mixed series"
    warm = next(value for value in results if value["case"] == "read" and value["warm_reads"])
    reference = next(
        value for value in results if value["case"] == "read" and value["rows"] == 1562 and value["warm_reads"]
    )
    transfers = next(value for value in results if value["case"] == "transfers")
    batches = [value["batch"] for value in results if value["batch"] is not None]
    summary = {
        "cold_admit_and_window_to_paint": summarize(
            [value["cold"]["open_admit_and_window_to_paint_ms"] for value in results[:cold_count]]
        ),
        "warm_reference_1562_read_to_paint": summarize([value["end_to_paint_ms"] for value in reference["warm_reads"]]),
        "warm_stress_10000_read_to_paint": summarize([value["end_to_paint_ms"] for value in warm["warm_reads"]]),
        "warm_filter_to_paint": summarize([value["end_to_paint_ms"] for value in warm["filters"]]),
        "warm_select_to_paint": summarize([value["end_to_paint_ms"] for value in warm["selections"]]),
        "warm_transfer_read_to_paint": summarize([value["end_to_paint_ms"] for value in transfers["warm_reads"]]),
        "warm_transfer_tab_to_paint": summarize([value["end_to_paint_ms"] for value in transfers["filters"]]),
        "batch_confirm_to_visible_refresh": summarize(
            [value["confirm_click_to_visible_refresh_ms"] for value in batches]
        ),
        "batch_preview_to_modal_paint": summarize([value["preview_request_to_modal_paint_ms"] for value in batches]),
        "native_size": size,
        "children": len(children),
        "raw_exits": [value["raw_exit"] for value in children],
        "source_fingerprint": next(iter(fingerprints)),
        "empirical_quantile": "nearest-rank; cold5 interpreted as range",
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2), flush=True)


parser = argparse.ArgumentParser()
sub = parser.add_subparsers(dest="action", required=True)
p = sub.add_parser("prepare")
p.add_argument("--directory", required=True, type=located)
p = sub.add_parser("prepare-transfers")
p.add_argument("--inputs", required=True, type=located)
p = sub.add_parser("run")
p.add_argument("--case", choices=("read", "batch", "transfers"), required=True)
p.add_argument("--template", type=located, required=True)
p.add_argument("--directory", type=located, required=True)
p.add_argument("--samples", type=int, default=20)
p.add_argument("--size", default="1280x800", choices=("900x672", "1280x800"))
p = sub.add_parser("orchestrate")
p.add_argument("--inputs", type=located, required=True)
p.add_argument("--output", type=located, required=True)
p.add_argument("--size", default="1280x800", choices=("900x672", "1280x800"))
p.add_argument("--cold", type=int, default=5)
p.add_argument("--warm", type=int, default=20)
p.add_argument("--batches", type=int, default=20)
args = parser.parse_args()
if args.action == "prepare-transfers":
    print(
        json.dumps(
            {
                "public_synthetic": True,
                "prepared": str(prepare_transfers(args.inputs)),
                "source_fingerprint": runtime_fingerprint(),
            }
        ),
        flush=True,
    )
elif args.action == "prepare":
    args.directory.mkdir(parents=True, exist_ok=False)
    print(json.dumps(prepare(args.directory / "read-10000", 10000)), flush=True)
    print(json.dumps(prepare(args.directory / "batch-1562", 1562)), flush=True)
elif args.action == "run":
    run(args.case, args.template, args.directory, args.samples, args.size)
else:
    orchestrate(args.inputs, args.output, args.size, args.cold, args.warm, args.batches)
