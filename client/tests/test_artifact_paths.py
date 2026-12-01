from pathlib import Path

import pytest
from parsetrail.core.artifact_paths import InvalidArtifactName, resolve_artifact_destination


def test_resolves_plain_installer_name(tmp_path: Path) -> None:
    assert (
        resolve_artifact_destination(tmp_path, "parsetrail_setup.exe", allowed_suffixes={".exe"})
        == (tmp_path / "parsetrail_setup.exe").resolve()
    )


@pytest.mark.parametrize(
    "untrusted_name",
    [
        "",
        ".",
        "..",
        "../setup.exe",
        "subdir/setup.exe",
        "subdir\\setup.exe",
        "/tmp/setup.exe",
        "setup.py",
    ],
)
def test_rejects_unsafe_artifact_names(tmp_path: Path, untrusted_name: str) -> None:
    with pytest.raises(InvalidArtifactName):
        resolve_artifact_destination(tmp_path, untrusted_name, allowed_suffixes={".exe"})


def test_installer_suffix_matching_is_case_insensitive(tmp_path: Path) -> None:
    assert (
        resolve_artifact_destination(tmp_path, "setup.EXE", allowed_suffixes={".Exe"})
        == (tmp_path / "setup.EXE").resolve()
    )
