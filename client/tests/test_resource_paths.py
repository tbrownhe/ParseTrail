from pathlib import Path

import pytest
from parsetrail.core import resource_paths


def test_source_resources_are_rooted_at_client_independent_of_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delattr(resource_paths.sys, "_MEIPASS", raising=False)
    monkeypatch.chdir(tmp_path)

    assert resource_paths.resource_path("parsetrail/build-metadata.json") == (
        Path(resource_paths.__file__).resolve().parents[3] / "parsetrail/build-metadata.json"
    )


def test_frozen_resources_use_the_resolved_bundle_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resource_paths.sys, "_MEIPASS", str(tmp_path / "bundle" / ".."), raising=False)

    assert resource_paths.resource_path("parsetrail/build-metadata.json") == (
        tmp_path.resolve() / "parsetrail/build-metadata.json"
    )
