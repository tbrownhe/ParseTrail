"""Bounded PDF reuse ends with the confirmed synchronous import operation."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError

import pytest
from parsetrail.core import bounded_pdf_text as module
from parsetrail.core.worker_limits import WorkerError, WorkerLimits

from .scoped_preferences_helpers import isolated_preferences


@pytest.fixture
def worker(monkeypatch):
    calls = []

    def run(mode, source, **kwargs):
        calls.append((mode, source, kwargs["limits"]))
        return b'{"pages":["Public synthetic text"],"metadata":{"Title":"Synthetic"}}'

    monkeypatch.setattr(module, "run_worker", run)
    return calls


def test_reuses_only_exact_source_mode_and_limits_inside_operation(worker):
    with module.pdf_decode_operation():
        first = module.decode_pdf(b"synthetic one")
        assert module.decode_pdf(b"synthetic one") is first
        module.decode_pdf(b"synthetic two")
        module.decode_pdf_layout(b"synthetic one")
        module.decode_pdf_default_layout(b"synthetic one")
        module.decode_pdf(b"synthetic one", WorkerLimits(wall_seconds=10))
        with pytest.raises(FrozenInstanceError):
            first.pages = ("changed",)
    assert len(worker) == 5
    module.decode_pdf(b"synthetic one")
    module.decode_pdf(b"synthetic one")
    assert len(worker) == 7
    assert module._operation_decodes.get() is None


def test_cancellation_is_checked_before_cached_return_and_after_worker(worker):
    with module.pdf_decode_operation():
        module.decode_pdf(b"synthetic")
        with pytest.raises(WorkerError, match="cancelled"):
            module.decode_pdf(b"synthetic", cancelled=lambda: True)
        assert len(worker) == 1
        hit_checks = iter((False, True))
        with pytest.raises(WorkerError, match="cancelled"):
            module.decode_pdf(b"synthetic", cancelled=lambda: next(hit_checks))
        assert len(worker) == 1
        checks = iter((False, True))
        with pytest.raises(WorkerError, match="cancelled"):
            module.decode_pdf(b"new synthetic", cancelled=lambda: next(checks))
        assert len(worker) == 2
        module.decode_pdf(b"new synthetic")
        assert len(worker) == 3  # Cancelled output was not retained.


def test_refused_output_and_failures_are_never_cached(worker, monkeypatch):
    good = module.run_worker
    with module.pdf_decode_operation():
        monkeypatch.setattr(module, "run_worker", lambda *_a, **_k: b'{"pages":[],"metadata":{}}')
        with pytest.raises(WorkerError, match="invalid_output"):
            module.decode_pdf(b"synthetic")
        monkeypatch.setattr(module, "run_worker", good)
        module.decode_pdf(b"synthetic")
    assert len(worker) == 1


@pytest.mark.parametrize("failure", [RuntimeError("failure"), WorkerError("cancelled")])
def test_operation_clears_references_and_resets_context_on_failure(worker, failure):
    held = None
    with pytest.raises(type(failure)):
        with module.pdf_decode_operation():
            module.decode_pdf(b"synthetic")
            held = module._operation_decodes.get()
            raise failure
    assert held == {}
    assert module._operation_decodes.get() is None
    with module.pdf_decode_operation():
        module.decode_pdf(b"synthetic")
    assert len(worker) == 2


def test_nested_operations_and_threads_are_isolated(worker):
    with module.pdf_decode_operation():
        first = module.decode_pdf(b"synthetic")
        with module.pdf_decode_operation():
            assert module.decode_pdf(b"synthetic") is not first
        assert module.decode_pdf(b"synthetic") is first
        with ThreadPoolExecutor(max_workers=1) as pool:
            other = pool.submit(module.decode_pdf, b"synthetic").result()
            assert other is not first
    assert len(worker) == 3


def test_capital_import_prepares_once_then_commits_and_reads_without_decoding(tmp_path, monkeypatch):
    import json

    # Build an isolated catalog from the public Capital Auto declaration.
    from pathlib import Path

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from parsetrail.core import source_pipeline as pipeline
    from parsetrail.core.data_catalog import key_id_for_public_key
    from parsetrail.core.import_accounts import ImportAccountChoice, prepare_import_accounts
    from parsetrail.core.profile_store import FinancialAccount, ProfileStore
    from parsetrail.core.workspace import Workspace
    from scripts.catalog_release import signed_catalog_bytes

    from devtools.parser_engine_pilot.synthetic_family_sources import family_sources

    pilot = Path(__file__).resolve().parents[2] / "devtools/parser_engine_pilot"
    case = next(c for c in family_sources() if c.definition_name == "capital-one-loan-pilot-definition.json")
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    (definitions / case.definition_name).write_bytes((pilot / case.definition_name).read_bytes())
    (definitions / "account-contexts.json").write_text(
        json.dumps({"pdf_capitaloneauto_202402": {"institution_key": "capital_one", "kind": "liability"}})
    )
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    snapshot, signature, _ = signed_catalog_bytes(definitions, private, release_sequence=1, source_revision="a" * 40)
    workspace = Workspace.create(
        tmp_path / "profile.db",
        tmp_path / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    workspace.catalog_cache.activate(snapshot, signature)
    source = tmp_path / "public-synthetic.pdf"
    source.write_bytes(case.source)
    run_worker = module.run_worker
    calls = []

    def run(*args, **kwargs):
        calls.append(args[0])
        return run_worker(*args, **kwargs)

    monkeypatch.setattr(module, "run_worker", run)
    seen = []
    parsed = []
    parse = pipeline.parse_loan_history

    def parse_once(*args, **kwargs):
        parsed.append(True)
        return parse(*args, **kwargs)

    monkeypatch.setattr(pipeline, "parse_loan_history", parse_once)

    def no_more_parsing(*_args, **_kwargs):
        pytest.fail("Source parsing or PDF decoding after review")

    def review(_path, proposed):
        seen.append(proposed)
        assert calls == ["pdf_text_simple"] and len(parsed) == 1
        calls.clear()  # Start at the confirmed review boundary.
        monkeypatch.setattr(pipeline, "parse_loan_history", no_more_parsing)
        monkeypatch.setattr(module, "run_worker", no_more_parsing)
        account = FinancialAccount(
            "loan",
            "Synthetic Auto Loan",
            "liability",
            "capital_one",
            tracking_scope="principal_component",
            product_type="loan",
        )
        return prepare_import_accounts(
            proposed,
            tuple(ImportAccountChoice(g.group_id, account.id) for g in proposed.groups),
            proposed.recognition.candidates[0].parser_id,
            new_accounts=(account,),
        )

    result = workspace.import_file(source, review_import=review)
    assert len(seen) == 1 and calls == [] and len(parsed) == 1
    assert module._operation_decodes.get() is None
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.load_import(result.source_sha256).source == case.source
        assert store.source_account_bindings(result.source_sha256)[0].ledger_account_id == "loan"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.loan_review_snapshot(preferences=workspace.preferences()).components
        assert store.document_summaries()
    assert (
        workspace.import_file(result.organization.destination, review_import=no_more_parsing).status
        == "already_imported"
    )


@pytest.mark.parametrize(
    ("definition_name", "modes"),
    (
        ("capital-one-loan-pilot-definition.json", ["pdf_text_simple"]),
        ("usbank-rei-card-pilot-definition.json", ["pdf_text_simple", "pdf_text_fixed"]),
    ),
    ids=("simple", "distinct-layout"),
)
def test_headless_import_reuses_only_matching_decode_and_exact_retry_skips_worker(
    tmp_path, monkeypatch, definition_name, modes
):
    from pathlib import Path

    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.source_import import import_catalog_source
    from parsetrail.core.source_pipeline import build_source_evidence

    from devtools.parser_engine_pilot.synthetic_family_sources import family_sources
    from devtools.parser_engine_pilot.test_family_source_admission import signed_catalog

    case = next(case for case in family_sources() if case.definition_name == definition_name)
    declaration = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / definition_name).read_bytes()
    catalog = signed_catalog((declaration,))
    uncached_evidence = build_source_evidence(case.source, declaration, suffix=".pdf").model_dump_json()
    calls, held = [], []
    original = module.run_worker

    def run(mode, *args, **kwargs):
        calls.append(mode)
        held.append(module._operation_decodes.get())
        return original(mode, *args, **kwargs)

    monkeypatch.setattr(module, "run_worker", run)
    with ProfileStore.create(tmp_path / "headless.db") as store:
        result = import_catalog_source(store, case.source, catalog=catalog, suffix=".pdf")
        assert result.status == "imported" and calls == modes
        assert result.evidence.model_dump_json() == uncached_evidence
        assert held and all(cache == {} for cache in held)
        assert module._operation_decodes.get() is None

        def no_new_work(*_args, **_kwargs):
            pytest.fail("An exact-source retry must reuse its saved evidence")

        monkeypatch.setattr(module, "run_worker", no_new_work)
        retry = import_catalog_source(store, case.source, catalog=catalog, suffix=".pdf", parse=no_new_work)
        assert retry.status == "already_imported"
        assert retry.evidence.model_dump_json() == result.evidence.model_dump_json()
        assert store.load_import(result.source_sha256).source == case.source
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


@pytest.mark.parametrize("cancel", (False, True), ids=("parse-refusal", "cancel-after-route"))
def test_headless_scope_clears_decoded_pages_after_refusal_or_cancellation(tmp_path, cancel):
    from pathlib import Path
    from threading import Event

    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.source_import import ImportCancelled, import_catalog_source
    from parsetrail.core.source_pipeline import SourcePipelineError

    from devtools.parser_engine_pilot.synthetic_family_sources import family_sources
    from devtools.parser_engine_pilot.test_family_source_admission import signed_catalog

    name = "capital-one-loan-pilot-definition.json"
    case = next(case for case in family_sources() if case.definition_name == name)
    catalog = signed_catalog(((Path(__file__).parents[2] / "devtools/parser_engine_pilot" / name).read_bytes(),))
    stopped, held = Event(), []

    def refuse_after_routing(*_args, **_kwargs):
        cache = module._operation_decodes.get()
        assert cache  # Routing already decoded these exact source bytes.
        held.append(cache)
        if cancel:
            stopped.set()
        raise SourcePipelineError("synthetic_refusal")

    with ProfileStore.create(tmp_path / "refused.db") as store:
        with pytest.raises(ImportCancelled if cancel else SourcePipelineError):
            import_catalog_source(
                store,
                case.source,
                catalog=catalog,
                suffix=".pdf",
                parse=refuse_after_routing,
                cancelled=stopped.is_set,
            )
        assert held == [{}] and module._operation_decodes.get() is None
        assert store.source_ids() == ()


def test_selected_headless_preparation_owns_one_decode_scope(monkeypatch):
    import hashlib
    from pathlib import Path

    from parsetrail.core.format_recognition import FormatSelection, catalog_digest
    from parsetrail.core.source_import import prepare_catalog_source

    from devtools.parser_engine_pilot.synthetic_family_sources import family_sources
    from devtools.parser_engine_pilot.test_family_source_admission import signed_catalog

    name = "capital-one-loan-pilot-definition.json"
    case = next(case for case in family_sources() if case.definition_name == name)
    catalog = signed_catalog(((Path(__file__).parents[2] / "devtools/parser_engine_pilot" / name).read_bytes(),))
    entry = catalog.definitions[0]
    selection = FormatSelection(
        hashlib.sha256(case.source).hexdigest(),
        ".pdf",
        catalog_digest(catalog),
        entry.identity.parser_id,
        entry.identity.revision,
        entry.sha256,
    )
    original = module.run_worker
    calls = []

    def run(mode, *args, **kwargs):
        calls.append(mode)
        return original(mode, *args, **kwargs)

    monkeypatch.setattr(module, "run_worker", run)
    result = prepare_catalog_source(case.source, catalog=catalog, suffix=".pdf", selection=selection)
    assert calls == ["pdf_text_simple"] and module._operation_decodes.get() is None
    assert result.source == case.source and result.evidence.source_sha256 == selection.source_sha256
